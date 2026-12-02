"""Import of ETABS "Element Forces - Beams" tables into span demands.

An ETABS beam object is matched to a span through a map table with one row per object:

    span_id, story, beam (or unique_name), face_station, reverse

- ``face_station`` is the ETABS station of the left support face, in the length unit of the table. Blank means
  half of ``c1_left``, because ETABS stations start at the joint. A negative value places an object that starts
  inside the span: a span split in two objects has two rows.
- ``reverse = yes`` when the ETABS i-end is at the right face of the span.

Sign of M3: positive M3 is taken as positive moment (bottom in tension), the ETABS convention for a beam with its
local axis 2 pointing up. ``flip_moment`` changes it for the whole table. Under gravity, the end moments should come
out negative; the import warns when most of them do not.

Everything here is plain Python, so it is used from the command line, from the app and from the tests.
"""
from __future__ import annotations

import csv
import io
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .model import Demand, InputError, Span

SHEET = "Element Forces - Beams"
TOL_STATION = 5.0          # mm: stations this close to a face are taken at the face

ALIASES = {
    "story": ("story",),
    "beam": ("beam", "label", "frame"),
    "unique": ("uniquename", "unique"),
    "combo": ("outputcase", "combo", "loadcasecombo", "loadcase", "case"),
    "station": ("station",),
    "v2": ("v2",),
    "m3": ("m3",),
}
FLAGS = {"yes": True, "true": True, "1": True, "no": False, "false": False, "0": False, "": False}


@dataclass(frozen=True)
class EtabsUnits:
    """Factors from the units of an ETABS table to mm, kN and kN.m."""

    name: str
    length: float
    force: float
    moment: float


_LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
_FORCE = {"n": 0.001, "kn": 1.0, "kgf": 0.00980665, "tonf": 9.80665, "tf": 9.80665, "lb": 0.00444822, "kip": 4.44822}
UNIT_SETS = {name: EtabsUnits(name, _LENGTH[ln], _FORCE[f.lower()], _FORCE[f.lower()] * _LENGTH[ln] / 1000.0)
             for name, f, ln in (("kN-m", "kN", "m"), ("tonf-m", "tonf", "m"), ("kgf-cm", "kgf", "cm"),
                                 ("N-mm", "N", "mm"), ("kip-ft", "kip", "ft"), ("kip-in", "kip", "in"))}


@dataclass
class ForceTable:
    rows: List[dict]                       # story, beam, unique, combo, station, v2, m3
    units: Optional[str] = None            # detected from the units row of the export, if any

    @property
    def combos(self) -> List[str]:
        return sorted({r["combo"] for r in self.rows})


@dataclass(frozen=True)
class MapRow:
    span_id: str
    story: str
    beam: str = ""
    unique: str = ""
    face_station: Optional[float] = None
    reverse: bool = False


@dataclass
class Imported:
    demands: Dict[str, Tuple[Demand, ...]]
    gravity: Dict[str, Tuple[float, float]]     # kN at the left and right faces
    warnings: List[str] = field(default_factory=list)
    stations: Dict[str, int] = field(default_factory=dict)

    def apply(self, spans: Sequence[Span], use_gravity: bool = True) -> List[Span]:
        """Spans with the imported demands. With use_gravity, Vg replaces the line loads of the spans it covers."""
        out = []
        for s in spans:
            changes = {}
            if s.id in self.demands:
                changes["demands"] = self.demands[s.id]
            if use_gravity and s.id in self.gravity:
                left, right = self.gravity[s.id]
                changes.update(vg_left=left, vg_right=right, w_dead=None, w_live=None, w_snow=None)
            out.append(replace(s, **changes) if changes else s)
        return out


# ------------------------------------------------------------------------------------------------------- reading
def _norm(text: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _number(value: object, what: str, row: int) -> float:
    raw = str(value if value is not None else "").strip().replace(",", "")
    try:
        out = float(raw)
    except ValueError:
        raise InputError(f"ETABS table, row {row}: {what} is not a number ('{value}').") from None
    if not math.isfinite(out):
        raise InputError(f"ETABS table, row {row}: {what} is not a finite number.")
    return out


def _columns(header: Sequence[object]) -> Dict[str, int]:
    names = [_norm(h) for h in header]
    found = {}
    for key, aliases in ALIASES.items():
        for alias in aliases:
            if alias in names:
                found[key] = names.index(alias)
                break
    missing = [k for k in ("story", "combo", "station", "v2", "m3") if k not in found]
    if missing or not ({"beam", "unique"} & set(found)):
        raise InputError("This is not an ETABS 'Element Forces - Beams' table: it needs Story, Beam or UniqueName, "
                         f"Output Case, Station, V2 and M3. Found: {', '.join(str(h) for h in header if h)}.")
    return found


def _units_row(cells: Sequence[object], cols: Dict[str, int]) -> Optional[str]:
    """For an ETABS units row ('m', 'kN', 'kN-m'): the unit set it names, or '' if it is not one of UNIT_SETS.
    None if the row holds data."""
    get = lambda k: str(cells[cols[k]] if cols[k] < len(cells) and cells[cols[k]] is not None else "").strip()
    for key in ("station", "m3"):
        try:
            float(get(key))
            return None
        except ValueError:
            pass
    moment = re.sub(r"[\s·.]", "-", get("m3")).lower()
    return next((name for name in UNIT_SETS if name.lower() == moment), "")


def _grid(data: bytes | str, filename: str) -> List[List[object]]:
    if isinstance(data, bytes) and filename.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl                                        # only needed for Excel files
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            sheet = SHEET if SHEET in book.sheetnames else book.sheetnames[0]
            return [list(r) for r in book[sheet].iter_rows(values_only=True) if any(c is not None for c in r)]
        finally:
            book.close()
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            data = data.decode("latin-1")
    lines = [ln for ln in data.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not lines:
        raise InputError("The ETABS table is empty.")
    sample = lines[1] if len(lines) > 1 else lines[0]
    delimiter = max(("\t", ";", ","), key=sample.count)
    return [row for row in csv.reader(lines, delimiter=delimiter)]


def read_forces(data: bytes | str, filename: str = "") -> ForceTable:
    """Rows of an ETABS beam force table, from CSV, TSV (pasted from Excel) or XLSX.

    The title row ("TABLE: Element Forces - Beams") and the units row are skipped; the units row also sets
    ``units`` when it names one of UNIT_SETS.
    """
    grid = _grid(data, filename)
    start = next((i for i, r in enumerate(grid) if {"station", "m3"} <= {_norm(c) for c in r}), None)
    if start is None:
        _columns(grid[0])                                      # raises with the columns found
    cols = _columns(grid[start])
    body, units = grid[start + 1:], None
    if body:
        units = _units_row(body[0], cols)
        if units is not None:
            body = body[1:]
            units = units or None
    rows = []
    for i, cells in enumerate(body, start=start + 2):
        cell = lambda k: cells[cols[k]] if k in cols and cols[k] < len(cells) else None
        if all(c in (None, "") for c in cells):
            continue
        rows.append(dict(story=str(cell("story") or "").strip(), beam=str(cell("beam") or "").strip(),
                         unique=str(cell("unique") or "").strip(), combo=str(cell("combo") or "").strip(),
                         station=_number(cell("station"), "Station", i), v2=_number(cell("v2"), "V2", i),
                         m3=_number(cell("m3"), "M3", i)))
    if not rows:
        raise InputError("The ETABS table has a header but no data rows.")
    return ForceTable(rows, units)


MAP_COLUMNS = ("span_id", "story", "beam", "unique_name", "face_station", "reverse")


def read_map(data: bytes | str) -> List[MapRow]:
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(data))
    header = [h.strip() for h in reader.fieldnames or []]
    reader.fieldnames = header
    unknown = [h for h in header if h not in MAP_COLUMNS]
    if unknown or not {"span_id", "story"} <= set(header) or not {"beam", "unique_name"} & set(header):
        raise InputError("Map table: the columns are span_id, story, beam or unique_name, and optionally "
                         f"face_station and reverse (got {', '.join(header) or 'none'}).")
    out = []
    for i, raw in enumerate(reader, start=2):
        cells = {k: (v or "").strip() for k, v in raw.items() if k}
        if not any(cells.values()):
            continue
        if not cells["span_id"] or not cells["story"] or not (cells.get("beam") or cells.get("unique_name")):
            raise InputError(f"Map table, line {i}: give span_id, story and beam or unique_name.")
        flag = cells.get("reverse", "").lower()
        if flag not in FLAGS:
            raise InputError(f"Map table, line {i}: reverse must be yes or no (got '{cells['reverse']}').")
        face = cells.get("face_station", "")
        out.append(MapRow(cells["span_id"], cells["story"], cells.get("beam", ""), cells.get("unique_name", ""),
                          _number(face, "face_station", i) if face else None, FLAGS[flag]))
    if not out:
        raise InputError("The map table has no rows.")
    return out


# ---------------------------------------------------------------------------------------------------- conversion
def _match(row: dict, m: MapRow) -> bool:
    if row["story"] != m.story:
        return False
    return row["unique"] == m.unique if m.unique else row["beam"] == m.beam


def _interpolate(points: Dict[float, float], x: float) -> Optional[float]:
    """Linear between the stations on each side of x; None if x is outside them."""
    xs = sorted(points)
    if not xs or x < xs[0] - TOL_STATION or x > xs[-1] + TOL_STATION:
        return None
    for a, b in zip(xs, xs[1:]):
        if a <= x <= b:
            return points[a] + (points[b] - points[a]) * (x - a) / (b - a) if b > a else points[a]
    return points[min(xs, key=lambda q: abs(q - x))]


def convert(table: ForceTable, mapping: Iterable[MapRow], spans: Dict[str, Span], units: str,
            design_combos: Iterable[str], e2_combos: Iterable[str] = (), gravity_combo: Optional[str] = None,
            flip_moment: bool = False) -> Imported:
    """Envelope of the design combinations at every station of every mapped span, in SI.

    - mu_pos, mu_neg and vu come from design_combos; vu_2e, from e2_combos (IMF, 18.4.2.3(b)).
    - Vg at each face comes from gravity_combo, interpolated between stations when needed.
    """
    if units not in UNIT_SETS:
        raise InputError(f"Unknown ETABS units '{units}': use one of {', '.join(UNIT_SETS)}.")
    u, sign = UNIT_SETS[units], (-1.0 if flip_moment else 1.0)
    design, e2 = set(design_combos), set(e2_combos)
    known = set(table.combos)
    for name, group in (("design", design), ("E doubled", e2), ("gravity", {gravity_combo} - {None})):
        if group - known:
            raise InputError(f"{name} combinations not in the ETABS table: {', '.join(sorted(group - known))}.")
    if not design and not e2 and gravity_combo is None:
        raise InputError("Choose at least one design combination.")

    mapping = list(mapping)
    warnings: List[str] = []
    per_span: Dict[str, Dict[int, dict]] = defaultdict(dict)
    gravity_v: Dict[str, Dict[float, float]] = defaultdict(dict)
    gravity_m: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
    counts: Dict[str, int] = defaultdict(int)
    for m in mapping:
        span = spans.get(m.span_id)
        if span is None:
            warnings.append(f"Map row for span '{m.span_id}': there is no such span; skipped.")
            continue
        face = m.face_station
        if face is None:
            if span.c1_left is None:
                raise InputError(f"Span {m.span_id}: give face_station in the map, or c1_left in the spans file.")
            face = span.c1_left / 2.0 / u.length
        rows = [r for r in table.rows if _match(r, m)]
        if not rows:
            warnings.append(f"Span {m.span_id}: no ETABS rows for story '{m.story}', "
                            f"{'unique name' if m.unique else 'beam'} '{m.unique or m.beam}'.")
            continue
        for r in rows:
            x = (r["station"] - face) * u.length
            if m.reverse:
                x = span.ln - x
            moment, shear = sign * r["m3"] * u.moment, abs(r["v2"]) * u.force
            if r["combo"] == gravity_combo:
                # stations inside the joint help to interpolate Vg at the face
                gravity_v[m.span_id][x] = max(shear, gravity_v[m.span_id].get(x, 0.0))
                if -TOL_STATION <= x <= TOL_STATION or abs(x - span.ln) <= TOL_STATION:
                    gravity_m[m.span_id].append((x, moment))
            if not -TOL_STATION <= x <= span.ln + TOL_STATION:
                continue                                       # inside the support
            x = min(max(x, 0.0), span.ln)
            if r["combo"] not in design and r["combo"] not in e2:
                continue
            counts[m.span_id] += 1
            env = per_span[m.span_id].setdefault(int(round(x)), {})
            if r["combo"] in design:
                env["mu_pos"] = max(env.get("mu_pos", 0.0), moment)
                env["mu_neg"] = max(env.get("mu_neg", 0.0), -moment)
                env["vu"] = max(env.get("vu", 0.0), shear)
            if r["combo"] in e2:
                env["vu_2e"] = max(env.get("vu_2e", 0.0), shear)

    demands = {}
    for sid, env in per_span.items():
        span = spans[sid]
        demands[sid] = tuple(Demand(min(float(x), span.ln), v.get("mu_pos"), v.get("mu_neg"), v.get("vu"), v.get("vu_2e"))
                             for x, v in sorted(env.items()))
        if len(demands[sid]) < 3:
            warnings.append(f"Span {sid}: only {len(demands[sid])} stations inside the span; add output stations in ETABS.")
    if design or e2:
        for sid in sorted({m.span_id for m in mapping if m.span_id in spans} - set(per_span)):
            warnings.append(f"Span {sid}: no design forces inside the span.")

    gravity = {}
    for sid, pts in gravity_v.items():
        span = spans[sid]
        left, right = _interpolate(pts, 0.0), _interpolate(pts, span.ln)
        if left is None or right is None:
            warnings.append(f"Span {sid}: the gravity combination has no stations at both faces; Vg not taken.")
            continue
        gravity[sid] = (left, right)
    if gravity_m:
        positive = sum(1 for pts in gravity_m.values() for _, mo in pts if mo > 0)
        total = sum(len(p) for p in gravity_m.values())
        if total and positive > total / 2:
            warnings.append(f"Under the gravity combination, {positive} of {total} end moments are positive. "
                            "ETABS usually gives negative moments at the supports: check the sign of M3 (flip_moment).")
    return Imported(demands, gravity, warnings, dict(counts))


def write_demands(handle, imported: Imported, units) -> None:
    """demands.csv in the units of the checker (``units`` is a units.Units)."""
    w = csv.writer(handle, lineterminator="\n")
    w.writerow(["span_id", "x", "mu_pos", "mu_neg", "vu", "vu_2e"])
    cell = lambda v, unit: "" if v is None else f"{units.output(v, unit)[0]:.4g}"
    for sid, dems in imported.demands.items():
        for d in dems:
            w.writerow([sid, cell(d.x, "mm"), cell(d.mu_pos, "kN.m"), cell(d.mu_neg, "kN.m"), cell(d.vu, "kN"),
                        cell(d.vu_2e, "kN")])
