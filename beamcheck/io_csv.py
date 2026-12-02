"""CSV input and output.

A blank cell means "not given", and zero is a real value. Unknown columns are rejected, so a misspelled
optional column cannot be ignored by mistake.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .checks import SpanReport
from .model import BarGroup, Demand, InputError, Span, Splice, StirrupZone
from .units import SI, Units

# column -> kind of quantity
SPAN_REQUIRED = {"span_id": "text", "ln": "length", "bw": "length", "h": "length", "cover": "length",
                 "fc": "stress", "fy": "stress", "fyt": "stress"}
SPAN_OPTIONAL = {
    "level": "text", "axis": "text", "frame_type": "text", "lam": "number", "layer_gap": "length",
    "bf": "length", "hf": "length", "w_dead": "line_load", "w_live": "line_load", "w_snow": "line_load",
    "sds": "number", "f_live": "number", "vg_left": "force", "vg_right": "force", "pu": "force",
    "slab_as": "area", "slab_fy": "stress", "slab_y": "length",
    "c1_left": "length", "c2_left": "length", "c1_right": "length", "c2_right": "length",
    "overhang_left": "length", "overhang_right": "length",
    "first_hoop_left": "length", "first_hoop_right": "length",
    "core_cover_left": "length", "core_cover_right": "length", "d_agg": "number", "skin_spacing": "length",
}
BAR_REQUIRED = {"span_id": "text", "face": "text", "n": "integer", "db": "number"}
BAR_OPTIONAL = {"layer": "integer", "x_start": "length", "x_end": "length", "y": "length",
                "start": "text", "end": "text", "embed_start": "length", "embed_end": "length", "length": "length"}
ZONE_REQUIRED = {"span_id": "text", "db": "number", "legs": "integer", "s": "length"}
ZONE_OPTIONAL = {"x_start": "length", "x_end": "length", "closed": "flag", "seismic_hooks": "flag",
                 "leg_spacing": "length"}
DEMAND_REQUIRED = {"span_id": "text", "x": "length"}
DEMAND_OPTIONAL = {"mu_pos": "moment", "mu_neg": "moment", "vu": "force", "vu_2e": "force"}
SPLICE_REQUIRED = {"span_id": "text", "face": "text", "db": "number", "x_start": "length", "x_end": "length"}
SPLICE_OPTIONAL = {"layer": "integer", "class_a": "flag"}

FLAGS = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False}


def _convert(text: str, kind: str, units: Units, place: str):
    if kind == "text":
        return text
    if kind == "flag":
        if text.lower() not in FLAGS:
            raise InputError(f"{place}: use yes or no (got '{text}').")
        return FLAGS[text.lower()]
    try:
        value = float(text)
    except ValueError:
        raise InputError(f"{place}: '{text}' is not a number (use a point for decimals).") from None
    if not math.isfinite(value):
        raise InputError(f"{place}: '{text}' is not a finite number.")
    if kind == "integer":
        if value != int(value):
            raise InputError(f"{place}: '{text}' must be a whole number.")
        return int(value)
    return value if kind == "number" else value * getattr(units, kind)


def read_table(path, required: Dict[str, str], optional: Dict[str, str], units: Units) -> List[dict]:
    """Rows as dicts that hold only the cells that were given."""
    path = Path(path)
    kinds = {**required, **optional}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = [name.strip() for name in reader.fieldnames or []]
        reader.fieldnames = header
        missing = [name for name in required if name not in header]
        unknown = [name for name in header if name not in kinds]
        repeated = sorted({name for name in header if header.count(name) > 1})
        for label, names in (("missing", missing), ("unknown", unknown), ("repeated", repeated)):
            if names:
                raise InputError(f"{path.name}: {label} columns: {', '.join(repr(n) for n in names)}.")
        rows = []
        for raw in reader:
            place = f"{path.name}, line {reader.line_num}"
            if raw.get(None):
                raise InputError(f"{place}: more cells than columns.")
            cells = {name: (value or "").strip() for name, value in raw.items() if name is not None}
            if not any(cells.values()):
                continue
            for name in required:
                if not cells[name]:
                    raise InputError(f"{place}: '{name}' is empty.")
            rows.append({name: _convert(text, kinds[name], units, f"{place}, '{name}'")
                         for name, text in cells.items() if text})
        return rows


def _group(rows: List[dict], cls, known: set, file_name: str) -> Dict[str, list]:
    groups: Dict[str, list] = {}
    for row in rows:
        span_id = row.pop("span_id")
        if span_id not in known:
            raise InputError(f"{file_name}: span '{span_id}' is not in the spans file.")
        groups.setdefault(span_id, []).append(cls(**row))
    return groups


def read_spans(spans_csv, bars_csv, stirrups_csv, demands_csv=None, units: Units = SI,
               splices_csv=None) -> Tuple[List[Span], Dict[str, str]]:
    """Return the valid spans and, for the others, their id and error message.

    Errors in the files themselves (columns, cells, unknown spans) stop the run with InputError.
    """
    rows = read_table(spans_csv, SPAN_REQUIRED, SPAN_OPTIONAL, units)
    ids = [row["span_id"] for row in rows]
    if not ids:
        raise InputError(f"{Path(spans_csv).name}: there are no spans.")
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise InputError(f"{Path(spans_csv).name}: repeated span_id: {', '.join(repeated)}.")
    known = set(ids)

    zone_rows = read_table(stirrups_csv, ZONE_REQUIRED, ZONE_OPTIONAL, units)
    for row in zone_rows:
        row.setdefault("x_start", 0.0)
        row.setdefault("x_end", None)
    bars = _group(read_table(bars_csv, BAR_REQUIRED, BAR_OPTIONAL, units), BarGroup, known, Path(bars_csv).name)
    zones = _group(zone_rows, StirrupZone, known, Path(stirrups_csv).name)
    demands: Dict[str, list] = {}
    if demands_csv:
        demands = _group(read_table(demands_csv, DEMAND_REQUIRED, DEMAND_OPTIONAL, units), Demand, known,
                         Path(demands_csv).name)
    splices: Dict[str, list] = {}
    if splices_csv:
        splices = _group(read_table(splices_csv, SPLICE_REQUIRED, SPLICE_OPTIONAL, units), Splice, known,
                         Path(splices_csv).name)

    spans, errors = [], {}
    for row in rows:
        span_id = row.pop("span_id")
        try:
            spans.append(Span(id=span_id, bars=tuple(bars.get(span_id, ())), stirrups=tuple(zones.get(span_id, ())),
                              demands=tuple(demands.get(span_id, ())),
                              splices=tuple(splices.get(span_id, ())), **row))
        except InputError as exc:
            errors[span_id] = str(exc)
    return spans, errors


# -------------------------------------------------------------------- output
def write_spans(handle, spans: List[Span], units: Units = SI) -> None:
    """spans.csv with every column that some span uses, in the given units. Bars and stirrups are not included."""
    kinds = {**SPAN_REQUIRED, **SPAN_OPTIONAL}
    used = [name for name in kinds if name == "span_id" or any(
        getattr(s, name, None) not in (None, "") for s in spans)]
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(used)
    for s in spans:
        row = []
        for name in used:
            value = s.id if name == "span_id" else getattr(s, name)
            kind = kinds[name]
            if value is None or kind == "text":
                row.append("" if value is None else value)
            else:
                factor = 1.0 if kind in ("number", "integer") else getattr(units, kind)
                row.append(f"{value / factor:.6g}")
        writer.writerow(row)


def _number(value: Optional[float], digits: int = 3) -> str:
    if value is None:
        return ""
    if math.isinf(value):
        return "inf"
    return f"{value:.{digits}f}" if abs(value) >= 1 or value == 0 else f"{value:.6g}"


RESULT_COLUMNS = ["span_id", "level", "axis", "check", "article", "location", "status", "demand", "capacity", "unit",
                  "ratio", "message"]


def write_results(path, reports: List[SpanReport], units: Units = SI) -> None:
    """One row per check. A ratio above 1 never complies."""
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(RESULT_COLUMNS)
        for rep in reports:
            for r in rep.results:
                demand, label = units.output(r.demand, r.unit)
                capacity, _ = units.output(r.capacity, r.unit)
                writer.writerow([rep.span.id, rep.span.level, rep.span.axis, r.check, r.article, r.location, r.status,
                                 _number(demand), _number(capacity), label, _number(r.ratio), r.message])


def summary_columns(units: Units) -> List[str]:
    force = units.output(0.0, "kN")[1]
    moment = units.output(0.0, "kN.m")[1].replace(".", "")
    return (["span_id", "level", "axis", "status", "n_ng", "n_no_data", "n_warn", "governing_check", "governing_article",
             "governing_location", "governing_ratio", "shear_capacity_ratio"]
            + [f"mpr_{k}_{moment}" for k in ("left_neg", "left_pos", "right_neg", "right_pos")]
            + [f"{k}_{force}" for k in ("vp_L", "vp_R", "vg_left", "vg_right", "ve_left", "ve_right")]
            + ["vc_zero_left", "vc_zero_right", "slab_in_mpr", "message"])


def write_summary(path, reports: List[SpanReport], errors: Dict[str, str], units: Units = SI) -> None:
    """One row per span, including those that could not be checked."""
    columns = summary_columns(units)
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for rep in reports:
            gov, shear, cap = rep.governing, rep.worst("shear_capacity"), rep.capacity
            force = lambda v: _number(units.output(v, "kN")[0])
            moment = lambda v: _number(units.output(v, "kN.m")[0])
            yes_no = lambda v: "yes" if v else "no"
            gravity = [cap.gravity.left, cap.gravity.right, cap.ve["left"], cap.ve["right"]] if cap.gravity else [None] * 4
            writer.writerow(
                [rep.span.id, rep.span.level, rep.span.axis, rep.status, rep.count("NG"), rep.count("NO DATA"),
                 rep.count("WARN"), gov.check if gov else "", gov.article if gov else "", gov.location if gov else "",
                 _number(gov.ratio) if gov else "", _number(shear.ratio) if shear else ""]
                + [moment(cap.mpr[k]) for k in ("left_neg", "left_pos", "right_neg", "right_pos")]
                + [force(v) for v in (cap.vp["L"], cap.vp["R"], *gravity)]
                + ([yes_no(rep.vc_zero["left"]), yes_no(rep.vc_zero["right"])] if rep.vc_zero else ["", ""])
                + [yes_no(rep.options.include_slab), ""])
        for span_id, message in errors.items():
            row = dict.fromkeys(columns, "")
            row.update(span_id=span_id, status="ERROR", message=message)
            writer.writerow([row[name] for name in columns])
