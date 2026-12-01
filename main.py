"""Command line: check every span in a set of CSV files and write the results.

    python main.py --spans spans.csv --bars bars.csv --stirrups stirrups.csv --outdir out
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from beamcheck import __version__
from beamcheck.checks import NG, NOT_COVERED, Options, check_span
from beamcheck.io_csv import read_spans, write_results, write_summary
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
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv=None) -> int:
    """Return 0 if every span was checked (even if some are NG) and 1 if there was an input error."""
    args = build_parser().parse_args(argv)
    units = SYSTEMS[args.units]
    options = Options(include_slab=args.slab_in_mpr, compression_steel=not args.no_compression_steel,
                      max_bar_length=args.max_bar_length)
    try:
        spans, errors = read_spans(args.spans, args.bars, args.stirrups, args.demands, units, args.splices)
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

    states = Counter(rep.status for rep in reports)
    print(f"{len(reports)} spans checked: " + (", ".join(f"{n} {s}" for s, n in sorted(states.items())) or "none"))
    failing = Counter(check for rep in reports for check in {r.check for r in rep.results if r.status == NG})
    for check, count in failing.most_common():
        print(f"  {check}: {count} spans NG")
    print("Not checked in this version: " + "; ".join(NOT_COVERED) + ".")
    for span_id, message in errors.items():
        print(f"ERROR {span_id}: {message}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
