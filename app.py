"""RC Beam Checker: web interface.

    streamlit run app.py

Load the CSV files (or the example), optionally the ETABS beam forces, and review every span: a table to filter
and sort, and for the selected span its checks, elevation, shear and flexure diagrams. Results download as CSV and
PDF. The checks are the same as on the command line (main.py).
"""
from __future__ import annotations

import io
import tempfile
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from beamcheck import __version__, etabs, plots, report_pdf
from beamcheck.checks import NG, NO_DATA, NOT_COVERED, OK, WARN, Options, SpanReport, check_span
from beamcheck.io_csv import read_spans, write_results, write_spans, write_summary
from beamcheck.model import InputError
from beamcheck.units import SYSTEMS

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "examples" / "smf_two_spans"
FILES = (("spans", True), ("bars", True), ("stirrups", True), ("demands", False), ("splices", False))
STATUS_STYLE = {NG: "color:#c62828;font-weight:600", "ERROR": "color:#c62828;font-weight:600",
                "INCOMPLETE": "color:#9a6700", NO_DATA: "color:#9a6700", WARN: "color:#9a6700", OK: "color:#1b7f4b"}


# ------------------------------------------------------------------------------------------------- computation
@st.cache_data(show_spinner=False, max_entries=8)
def parse_forces(data: bytes, name: str) -> etabs.ForceTable:
    return etabs.read_forces(data, name)


@st.cache_data(show_spinner="Checking the spans…", max_entries=8)
def run(files: Tuple[Tuple[str, bytes], ...], units: str, options: Options,
        etabs_args: Optional[tuple]) -> Tuple[list, Dict[str, str], Optional[etabs.Imported]]:
    """Read the files, apply the ETABS forces if given, and check every span."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for name, data in files:
            paths[name] = Path(tmp) / f"{name}.csv"
            paths[name].write_bytes(data)
        spans, errors = read_spans(paths["spans"], paths["bars"], paths["stirrups"], paths.get("demands"),
                                   SYSTEMS[units], paths.get("splices"))
    imported = None
    if etabs_args:
        forces, fname, mapping, eunits, design, e2, gravity, flip, use_gravity = etabs_args
        table = etabs.read_forces(forces, fname)
        imported = etabs.convert(table, etabs.read_map(mapping), {s.id: s for s in spans}, eunits, design, e2, gravity, flip)
        spans = imported.apply(spans, use_gravity)
    reports = []
    for span in spans:
        try:
            reports.append(check_span(span, options))
        except InputError as exc:
            errors[span.id] = str(exc)
    return reports, errors, imported


def _report(key: tuple, span_id: str) -> SpanReport:
    return next(r for r in run(*key)[0] if r.span.id == span_id)


@st.cache_data(show_spinner=False, max_entries=300)
def figure_png(key: tuple, span_id: str, kind: str, units: str) -> bytes:
    rep = _report(key, span_id)
    fig = plots.elevation(rep.span) if kind == "elevation" else getattr(plots, kind)(rep, SYSTEMS[units])
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130)
    return buf.getvalue()


@st.cache_data(show_spinner="Building the PDF…", max_entries=50)
def span_pdf(key: tuple, span_ids: Tuple[str, ...], units: str, meta: Tuple[Tuple[str, str], ...]) -> bytes:
    reports = [_report(key, s) for s in span_ids]
    return report_pdf.detailed(reports, SYSTEMS[units], dict(meta))


@st.cache_data(show_spinner="Building the PDF…", max_entries=8)
def summary_pdf(key: tuple, units: str, meta: Tuple[Tuple[str, str], ...]) -> bytes:
    reports, errors, _ = run(*key)
    return report_pdf.summary(reports, errors, SYSTEMS[units], dict(meta))


def table_of(reports: List[SpanReport], errors: Dict[str, str]) -> pd.DataFrame:
    rows = []
    for r in reports:
        gov, shear = r.governing, r.worst("shear_capacity")
        rows.append(dict(Span=r.span.id, Level=r.span.level, Axis=r.span.axis, Frame=r.span.frame_type.upper(),
                         Status=r.status, NG=r.count(NG), **{"No data": r.count(NO_DATA)},
                         Governing=gov.check.replace("_", " ") if gov else "", Article=gov.article if gov else "",
                         Ratio=gov.ratio if gov else None, **{"Shear D/C": shear.ratio if shear else None},
                         Failing=", ".join(sorted({x.check.replace("_", " ") for x in r.results if x.status == NG}))))
    for sid, msg in errors.items():
        rows.append(dict(Span=sid, Status="ERROR", Governing=msg))
    return pd.DataFrame(rows)


def checks_of(rep: SpanReport, units) -> pd.DataFrame:
    rows = []
    for r in rep.results:
        d, unit = units.output(r.demand, r.unit)
        c, _ = units.output(r.capacity, r.unit)
        rows.append(dict(Check=r.check.replace("_", " "), Article=r.article, Location=r.location, Status=r.status,
                         Demand=d, Capacity=c, Unit=unit, Ratio=r.ratio, Note=r.message))
    return pd.DataFrame(rows)


def csv_bytes(writer, *args) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "out.csv"
        writer(path, *args)
        return path.read_bytes()


def text_bytes(writer, *args) -> bytes:
    buf = io.StringIO()
    writer(buf, *args)
    return buf.getvalue().encode("utf-8")


def styled(df: pd.DataFrame, number_cols: List[str]):
    fmt = {c: (lambda v: "" if v is None or pd.isna(v) else ("inf" if v == float("inf") else f"{v:.3g}"
                                                             if abs(v) < 1 else f"{v:.2f}")) for c in number_cols}
    return df.style.map(lambda v: STATUS_STYLE.get(v, ""), subset=["Status"]).format(fmt)


# -------------------------------------------------------------------------------------------------------- input
def sidebar() -> Tuple[Optional[tuple], str, Options, Optional[tuple], Dict[str, str]]:
    st.sidebar.header("Input")
    source = st.sidebar.radio("Data", ["Example", "Upload CSV files"], horizontal=True)
    units = st.sidebar.selectbox("Units of the CSV files", list(SYSTEMS), format_func=lambda k: {
        "si": "SI: mm, MPa, kN", "kgf-cm": "kgf-cm: cm, kgf/cm², tf"}.get(k, k))
    meta: Dict[str, str] = {}
    files = []
    if source == "Example":
        for name, _ in FILES:
            files.append((name, (EXAMPLE / f"{name}.csv").read_bytes()))
        meta["Data"] = "example smf_two_spans"
        if units != "si":
            st.sidebar.warning("The example is in SI units.")
    else:
        for name, required in FILES:
            up = st.sidebar.file_uploader(f"{name}.csv" + ("" if required else " (optional)"), type=["csv"], key=f"up_{name}")
            if up is not None:
                files.append((name, up.getvalue()))
                meta[f"{name.capitalize()} file"] = up.name
        if not files or not {"spans", "bars", "stirrups"} <= {n for n, _ in files}:
            files = None

    with st.sidebar.expander("Forces from ETABS (optional)"):
        st.caption("Table *Element Forces - Beams* (CSV or XLSX) and a map from ETABS beams to spans: "
                   "span_id, story, beam or unique_name, face_station, reverse.")
        forces = st.file_uploader("ETABS beam forces", type=["csv", "txt", "tsv", "xlsx"], key="up_forces")
        mapping = st.file_uploader("Map of spans", type=["csv"], key="up_map")
        etabs_args = None
        if forces is not None and mapping is not None:
            try:
                table = parse_forces(forces.getvalue(), forces.name)
            except InputError as exc:
                st.error(str(exc))
                table = None
            if table is not None:
                names = list(etabs.UNIT_SETS)
                eunits = st.selectbox("Units of the ETABS table", names,
                                      index=names.index(table.units) if table.units in names else 0,
                                      help="Read from the units row of the export when it has one.")
                combos = table.combos
                gravity = st.selectbox("Gravity combination for Vg", ["(none)"] + combos,
                                       help="(1.2 + 0.2 SDS) D + f L for SMF; it replaces the line loads of the spans.")
                gravity = None if gravity == "(none)" else gravity
                e2 = st.multiselect("Combinations with E doubled (IMF, 18.4.2.3(b))", combos)
                design = st.multiselect("Design combinations", combos,
                                        default=[c for c in combos if c != gravity and c not in e2])
                flip = st.checkbox("Reverse the sign of M3", help="Use it if negative M3 is sagging in your model.")
                use_g = st.checkbox("Use Vg from the gravity combination", value=gravity is not None,
                                    disabled=gravity is None)
                etabs_args = (forces.getvalue(), forces.name, mapping.getvalue(), eunits, tuple(design), tuple(e2),
                              gravity, flip, use_g)
                meta["ETABS forces"] = f"{forces.name} ({eunits}); map {mapping.name}"

    with st.sidebar.expander("Options"):
        slab = st.checkbox("Include the slab steel in Mpr⁻", help="slab_as in spans.csv. Off by default.")
        comp = st.checkbox("Compression steel in Mn and Mpr", value=True)
        stock = st.number_input("Stock bar length (mm, 0 = off)", min_value=0.0, value=0.0, step=500.0)
    options = Options(include_slab=slab, compression_steel=comp, max_bar_length=stock or None)
    meta["Options"] = (f"slab steel in Mpr: {'yes' if slab else 'no'}; compression steel: {'yes' if comp else 'no'}"
                       + (f"; stock length {stock:g} mm" if stock else ""))
    return (tuple(files) if files else None), units, options, etabs_args, meta


# ---------------------------------------------------------------------------------------------------- the page
def main() -> None:
    st.set_page_config(page_title="RC Beam Checker", layout="wide")
    st.title("RC Beam Checker")
    st.caption(f"Version {__version__} · ACI 318-25, span by span · {report_pdf.DISCLAIMER}")
    files, units_name, options, etabs_args, meta = sidebar()
    units = SYSTEMS[units_name]
    if files is None:
        st.info("Upload spans.csv, bars.csv and stirrups.csv in the sidebar, or choose the example. "
                "The columns are described in the README.")
        return
    key = (files, units_name, options, etabs_args)
    meta_items = tuple(meta.items())
    try:
        reports, errors, imported = run(*key)
    except (InputError, OSError) as exc:
        st.error(f"Input error: {exc}")
        return

    states = Counter(r.status for r in reports)
    cols = st.columns(5)
    for col, (label, value) in zip(cols, (("Spans", len(reports) + len(errors)), ("OK", states.get(OK, 0)),
                                          ("NG", states.get(NG, 0)), ("Incomplete", states.get("INCOMPLETE", 0)),
                                          ("Error", len(errors)))):
        col.metric(label, value)
    if imported is not None:
        with st.expander(f"ETABS import: {len(imported.demands)} spans with forces, {len(imported.gravity)} with Vg, "
                         f"{len(imported.warnings)} warnings", expanded=bool(imported.warnings)):
            for w in imported.warnings:
                st.warning(w)
    with st.expander("Not checked in this version"):
        st.write("; ".join(NOT_COVERED) + ".")

    table = table_of(reports, errors)
    st.subheader("Spans")
    f1, f2, f3, f4 = st.columns(4)
    pick = lambda col, label, values: col.multiselect(label, sorted(v for v in set(values) if v))
    levels = pick(f1, "Level", table.get("Level", []))
    axes = pick(f2, "Axis", table.get("Axis", []))
    status = f3.multiselect("Status", ["NG", "INCOMPLETE", "OK", "ERROR"])
    failing = sorted({c for r in reports for c in {x.check.replace("_", " ") for x in r.results if x.status == NG}})
    check = f4.selectbox("Failing check", ["(any)"] + failing)
    shown = table
    for name, chosen in (("Level", levels), ("Axis", axes), ("Status", status)):
        if chosen:
            shown = shown[shown[name].isin(chosen)]
    if check != "(any)":
        shown = shown[shown["Failing"].fillna("").str.split(", ").apply(lambda xs: check in xs)]
    shown = shown.reset_index(drop=True)
    event = st.dataframe(styled(shown, ["Ratio", "Shear D/C"]), hide_index=True, width="stretch", height=320,
                         on_select="rerun", selection_mode="single-row", key="span_table")
    st.caption(f"{len(shown)} of {len(table)} spans. Select a row to see the span. A ratio above 1 never complies.")

    by_id = {r.span.id: r for r in reports}
    ids = [s for s in shown["Span"] if s in by_id] if len(shown) else []
    picked = event.selection.rows if event and event.selection else []
    default = shown["Span"][picked[0]] if picked and shown["Span"][picked[0]] in by_id else (ids[0] if ids else None)
    if default is None:
        st.info("No checked span matches the filters.")
    else:
        span_id = st.selectbox("Span", ids, index=ids.index(default))
        detail(by_id[span_id], units, key, meta_items)

    st.subheader("Downloads")
    d1, d2, d3, d4 = st.columns(4)
    d1.download_button("results.csv", csv_bytes(write_results, reports, units), "results.csv", "text/csv")
    d2.download_button("summary.csv", csv_bytes(write_summary, reports, errors, units), "summary.csv", "text/csv")
    # a PDF built from other data or options is not offered
    stamp = hash((key, meta_items))
    if d3.button("Build the summary PDF"):
        st.session_state["summary_pdf"] = (stamp, summary_pdf(key, units_name, meta_items))
    if st.session_state.get("summary_pdf", (None,))[0] == stamp:
        d3.download_button("Summary PDF", st.session_state["summary_pdf"][1], "summary.pdf", "application/pdf")
    chosen = [by_id[s] for s in ids]
    if len(chosen) > 60:
        d4.caption(f"Filter to 60 spans or fewer to build the PDF of the filtered spans ({len(chosen)} now).")
    elif d4.button(f"Build the PDF of the {len(chosen)} filtered spans"):
        st.session_state["filtered_pdf"] = (hash((stamp, tuple(ids))), span_pdf(key, tuple(ids), units_name, meta_items))
    if st.session_state.get("filtered_pdf", (None,))[0] == hash((stamp, tuple(ids))):
        d4.download_button("Filtered spans PDF", st.session_state["filtered_pdf"][1], "spans.pdf", "application/pdf")
    if imported is not None:
        e1, e2 = st.columns(2)
        e1.download_button("demands.csv from ETABS", text_bytes(etabs.write_demands, imported, units), "demands.csv",
                           "text/csv", help="Envelope of the design combinations, in the units of the CSV files.")
        e2.download_button("spans.csv with Vg from ETABS", text_bytes(write_spans, [r.span for r in reports], units),
                           "spans.csv", "text/csv")


def detail(rep: SpanReport, units, key: tuple, meta: Tuple[Tuple[str, str], ...]) -> None:
    st.markdown(f"#### {plots.title_of(rep.span)}")
    st.markdown(f"Status **{rep.status}** · {rep.count(NG)} NG · {rep.count(NO_DATA)} without data · "
                f"{rep.count(WARN)} warnings · {rep.capacity.gravity_note}")
    tab_checks, tab_elev, tab_shear, tab_flex = st.tabs(["Checks", "Elevation", "Shear", "Flexure"])
    with tab_checks:
        only = st.toggle("Only NG and NO DATA", key=f"only_{rep.span.id}")
        df = checks_of(rep, units)
        if only:
            df = df[df["Status"].isin([NG, NO_DATA])]
        st.dataframe(styled(df, ["Demand", "Capacity", "Ratio"]), hide_index=True, width="stretch")
    for tab, kind in ((tab_elev, "elevation"), (tab_shear, "shear"), (tab_flex, "flexure")):
        with tab:
            st.image(figure_png(key, rep.span.id, kind, key[1]), width="stretch")
    st.download_button(f"PDF of {rep.span.id}", span_pdf(key, (rep.span.id,), key[1], meta), f"{rep.span.id}.pdf",
                       "application/pdf", key=f"pdf_{rep.span.id}")


if __name__ == "__main__":
    main()
