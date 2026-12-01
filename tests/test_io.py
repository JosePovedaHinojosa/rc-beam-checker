"""CSV files, units and the command line."""
import csv
from pathlib import Path

import pytest

import main as cli
from beamcheck.checks import NOT_COVERED
from beamcheck.io_csv import read_spans
from beamcheck.model import InputError
from beamcheck.units import KGF_CM, SI

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "smf_two_spans"

SPANS = "span_id,ln,bw,h,cover,fc,fy,fyt,w_dead,w_live,sds\nA,6000,300,600,40,28,420,420,10,5,1.0\n"
BARS = "span_id,face,n,db,layer,x_start,x_end\nA,top,4,20,,,\nA,bottom,3,20,1,0,\n"
STIRRUPS = "span_id,db,legs,s,closed\nA,10,2,100,yes\n"


@pytest.fixture
def files(tmp_path):
    def write(spans=SPANS, bars=BARS, stirrups=STIRRUPS, demands=None):
        paths = []
        for name, text in (("spans.csv", spans), ("bars.csv", bars), ("stirrups.csv", stirrups), ("demands.csv", demands)):
            if text is None:
                paths.append(None)
                continue
            (tmp_path / name).write_text(text, encoding="utf-8")
            paths.append(tmp_path / name)
        return paths
    return write


def rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def run(paths, outdir, *extra):
    spans, bars, stirrups, demands = paths
    args = ["--spans", spans, "--bars", bars, "--stirrups", stirrups, "--outdir", outdir, *extra]
    if demands:
        args += ["--demands", demands]
    return cli.main([str(a) for a in args])


def test_blank_cells_are_not_given(files):
    spans, errors = read_spans(*files())
    assert errors == {}
    span = spans[0]
    assert (span.pu, span.overhang_left, span.f_live) == (None, None, 1.0)
    assert (span.bars[0].layer, span.bars[0].x_start, span.bars[0].x_end) == (1, 0.0, None)
    assert (span.stirrups[0].x_start, span.stirrups[0].x_end, span.stirrups[0].closed) == (0.0, None, True)


@pytest.mark.parametrize("changes, message", [
    (dict(spans=SPANS.replace("w_live", "wlive")), "unknown columns: 'wlive'"),
    (dict(spans=SPANS.replace("w_live", "w_dead")), "repeated columns: 'w_dead'"),
    (dict(bars=BARS.replace("face,", "fce,")), "missing columns: 'face'"),
    (dict(spans=SPANS.replace("6000", '"6,5"')), "not a number"),
    (dict(spans=SPANS.replace("6000", "nan")), "not a finite number"),
    (dict(spans=SPANS.replace("6000", "")), "'ln' is empty"),
    (dict(bars=BARS.replace("top,4", "top,4.5")), "whole number"),
    (dict(bars=BARS + "B,top,4,20,,,\n"), "span 'B' is not in the spans file"),
    (dict(spans=SPANS + SPANS.splitlines()[1] + "\n"), "repeated span_id"),
    (dict(spans=SPANS.splitlines()[0] + "\n"), "no spans"),
    (dict(stirrups=STIRRUPS.replace("yes", "maybe")), "yes or no"),
    (dict(stirrups=STIRRUPS.replace("yes", "yes,9")), "more cells than columns"),
])
def test_bad_files_stop_the_run(files, tmp_path, capsys, changes, message):
    paths = files(**changes)
    with pytest.raises(InputError, match=message):
        read_spans(*paths)
    assert run(paths, tmp_path / "out") == 1
    assert "Input error" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_files_saved_by_excel_are_read(files):
    paths = files()
    paths[0].write_text(SPANS, encoding="utf-8-sig")         # byte order mark
    assert read_spans(*paths)[0][0].id == "A"


def test_one_bad_span_does_not_hide_the_others(files, tmp_path, capsys):
    bad = "B,6000,300,600,40,28,420,420,10,5,1.0\n"          # it has no bars
    code = run(files(spans=SPANS + bad), tmp_path / "out")
    summary = {r["span_id"]: r for r in rows(tmp_path / "out" / "summary.csv")}
    assert code == 1
    assert summary["B"]["status"] == "ERROR" and "no top bars" in summary["B"]["message"]
    assert summary["A"]["status"] not in ("", "ERROR")
    assert "ERROR B" in capsys.readouterr().err


def test_both_unit_systems_give_the_same_ratios(files, tmp_path):
    demands = "span_id,x,mu_pos,mu_neg,vu\nA,0,40,150,120\n"
    assert run(files(demands=demands), tmp_path / "si") == 0

    def number(value, factor):
        return repr(value / factor)

    spans = ("span_id,ln,bw,h,cover,fc,fy,fyt,w_dead,w_live,sds\nA,600,30,60,4,"
             + ",".join(number(v, KGF_CM.stress) for v in (28, 420, 420)) + ","
             + ",".join(number(v, KGF_CM.line_load) for v in (10, 5)) + ",1.0\n")
    demands = "span_id,x,mu_pos,mu_neg,vu\nA,0," + ",".join(
        [number(40, KGF_CM.moment), number(150, KGF_CM.moment), number(120, KGF_CM.force)]) + "\n"
    stirrups = STIRRUPS.replace("2,100", "2,10")
    assert run(files(spans, BARS, stirrups, demands), tmp_path / "kgf", "--units", "kgf-cm") == 0

    si, kgf = rows(tmp_path / "si" / "results.csv"), rows(tmp_path / "kgf" / "results.csv")
    assert len(si) == len(kgf) > 20
    for a, b in zip(si, kgf):
        assert (a["check"], a["location"], a["status"]) == (b["check"], b["location"], b["status"])
        if a["ratio"]:
            assert float(a["ratio"]) == pytest.approx(float(b["ratio"]), abs=2e-3)
    labels = {(a["unit"], b["unit"]) for a, b in zip(si, kgf) if a["unit"]}
    assert labels == {("mm", "cm"), ("MPa", "kgf/cm2"), ("kN", "tf"), ("kN.m", "tf.m"), ("mm2", "cm2"),
                      ("mm2/mm", "cm2/cm"), ("-", "-"), ("bars", "bars")}


@pytest.mark.parametrize("value, unit, expected", [
    (25.0, "mm", 2.5), (500.0, "mm2", 5.0), (1.0, "mm2/mm", 0.1), (9.80665, "kN", 1.0), (98.0665, "kN.m", 10.0),
    (0.0980665 * 280, "MPa", 280.0), (0.5, "-", 0.5), (None, "kN", None),
])
def test_output_conversion(value, unit, expected):
    got, _ = KGF_CM.output(value, unit)
    assert got == (pytest.approx(expected) if expected is not None else None)
    assert SI.output(value, unit) == (value, unit)


def test_example_runs_and_lists_what_is_not_checked(tmp_path, capsys):
    paths = [EXAMPLE / f"{name}.csv" for name in ("spans", "bars", "stirrups", "demands")]
    assert run(paths, tmp_path) == 0
    summary = {r["span_id"]: r for r in rows(tmp_path / "summary.csv")}
    assert (summary["B1"]["status"], summary["B2"]["status"]) == ("OK", "NG")
    assert float(summary["B1"]["vg_left_kN"]) == pytest.approx(189.0)
    printed = capsys.readouterr().out
    assert all(item in printed for item in NOT_COVERED)


def test_slab_option_is_written_in_the_summary(files, tmp_path):
    spans = SPANS.replace("sds\n", "sds,slab_as,slab_y\n").replace("1.0\n", "1.0,700,75\n")
    run(files(spans=spans), tmp_path / "off")
    run(files(spans=spans), tmp_path / "on", "--slab-in-mpr")
    off, on = rows(tmp_path / "off" / "summary.csv")[0], rows(tmp_path / "on" / "summary.csv")[0]
    assert (off["slab_in_mpr"], on["slab_in_mpr"]) == ("no", "yes")
    assert float(on["mpr_left_neg_kNm"]) > float(off["mpr_left_neg_kNm"])
    assert on["mpr_left_pos_kNm"] == off["mpr_left_pos_kNm"]
