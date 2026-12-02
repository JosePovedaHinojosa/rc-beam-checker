"""Command line: check every span in a set of CSV files and write the results.

    python main.py --spans spans.csv --bars bars.csv --stirrups stirrups.csv --outdir out

ETABS forces and PDF reports are optional; see the README.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from beamcheck import __version__, etabs
from beamcheck.checks import NG, NOT_COVERED, Options, check_span
from beamcheck.io_csv import read_spans, write_results, write_spans, write_summary
from beamcheck.model import InputError
from beamcheck.units import SYSTEMS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ACI 318-25 checks for reinforced concrete beams.")
    parser.add_argument("--spans", required=True, help="one row per span")
    parser.add_argument("--bars", required=True, help="longitudinal bar groups")
    parser.add_argument("--stirrups", required=True, help="stirrup zones")
    parser.add_argument("--demands", help="factored actions from analysis (optional)")
    parser.add_argument("--splices", help="lap splices (optional)")
    parser.add_argument("--outdir", required=True, help="folder for results.csv and summary.csv")
    parser.add_argument("--units", choices=sorted(SYSTEMS), default="si",
                        help="si: mm, MPa, kN; kgf-cm: cm, kgf/cm2, tf. Diameters are always in mm")
    parser.add_argument("--slab-in-mpr", action="store_true", help="include the slab steel (slab_as) in Mpr")
    parser.add_argument("--no-compression-steel", action="store_true",
                        help="ignore compression steel in Mn and Mpr, as in hand calculations")
    parser.add_argument("--max-bar-length", type=float, metavar="MM",
                        help="stock bar length in mm; longer bars get a warning")
    group = parser.add_argument_group("ETABS forces")
    group.add_argument("--etabs", metavar="FILE", help="'Element Forces - Beams' table, CSV or XLSX")
    group.add_argument("--etabs-map", metavar="FILE", help="span_id, story, beam or unique_name, face_station, reverse")
    group.add_argument("--etabs-units", choices=sorted(etabs.UNIT_SETS), help="units of the table; read from it if blank")
    group.add_argument("--design-combos", metavar="A,B", help="default: every combination except --e2 and --gravity")
    group.add_argument("--e2-combos", metavar="A,B", default="", help="combinations with E doubled (IMF)")
    group.add_argument("--gravity-combo", metavar="NAME", help="combination for Vg at the faces; replaces line loads")
    group.add_argument("--flip-m3", action="store_true", help="reverse the sign of M3")
    group = parser.add_argument_group("PDF reports")
    group.add_argument("--pdf", action="store_true", help="write summary.pdf")
    group.add_argument("--pdf-spans", metavar="ng|all|ID,ID", help="write spans.pdf with the detailed report of these spans")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv=None) -> int:
    """Return 0 if every span was checked (even if some are NG) and 1 if there was an input error."""
    args = build_parser().parse_args(argv)
    units = SYSTEMS[args.units]
    options = Options(include_slab=args.slab_in_mpr, compression_steel=not args.no_compression_steel,
                      max_bar_length=args.max_bar_length)
    if bool(args.etabs) != bool(args.etabs_map):
        print("Input error: --etabs and --etabs-map go together.", file=sys.stderr)
        return 1
    imported = None
    try:
        spans, errors = read_spans(args.spans, args.bars, args.stirrups, args.demands, units, args.splices)
        if args.etabs:
            imported = _etabs(args, spans)
            spans = imported.apply(spans)
    except (InputError, OSError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 1

    reports = []
    for span in spans:
        try:
            reports.append(check_span(span, options))
        except InputError as exc:
            errors[span.id] = str(exc)

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    write_results(outdir / "results.csv", reports, units)
    write_summary(outdir / "summary.csv", reports, errors, units)
    if imported is not None:
        with (outdir / "demands_etabs.csv").open("w", newline="", encoding="utf-8") as handle:
            etabs.write_demands(handle, imported, units)
        with (outdir / "spans_etabs.csv").open("w", newline="", encoding="utf-8") as handle:
            write_spans(handle, spans, units)
        for warning in imported.warnings:
            print(f"ETABS: {warning}")
    if args.pdf or args.pdf_spans:
        from beamcheck import report_pdf                      # needs reportlab and matplotlib
        meta = {"Spans file": Path(args.spans).name}
        if args.pdf:
            (outdir / "summary.pdf").write_bytes(report_pdf.summary(reports, errors, units, meta))
        if args.pdf_spans:
            pick = args.pdf_spans.strip()
            chosen = [r for r in reports if pick == "all" or (pick == "ng" and r.status == NG)
                      or r.span.id in pick.split(",")]
            (outdir / "spans.pdf").write_bytes(report_pdf.detailed(chosen, units, meta))

    states = Counter(rep.status for rep in reports)
    print(f"{len(reports)} spans checked: " + (", ".join(f"{n} {s}" for s, n in sorted(states.items())) or "none"))
    failing = Counter(check for rep in reports for check in {r.check for r in rep.results if r.status == NG})
    for check, count in failing.most_common():
        print(f"  {check}: {count} spans NG")
    print("Not checked in this version: " + "; ".join(NOT_COVERED) + ".")
    for span_id, message in errors.items():
        print(f"ERROR {span_id}: {message}", file=sys.stderr)
    return 1 if errors else 0


def _etabs(args, spans) -> "etabs.Imported":
    table = etabs.read_forces(Path(args.etabs).read_bytes(), args.etabs)
    unit = args.etabs_units or table.units
    if unit is None:
        raise InputError("the ETABS table has no units row: give --etabs-units.")
    split = lambda text: [c.strip() for c in (text or "").split(",") if c.strip()]
    e2, gravity = split(args.e2_combos), args.gravity_combo
    design = split(args.design_combos) if args.design_combos else [c for c in table.combos if c != gravity and c not in e2]
    mapping = etabs.read_map(Path(args.etabs_map).read_bytes())
    imported = etabs.convert(table, mapping, {s.id: s for s in spans}, unit, design, e2, gravity, args.flip_m3)
    print(f"ETABS: {len(imported.demands)} spans with forces ({unit}); Vg from '{gravity}' in {len(imported.gravity)}"
          if gravity else f"ETABS: {len(imported.demands)} spans with forces ({unit})")
    return imported


if __name__ == "__main__":
    sys.exit(main())
