"""Figures, PDF reports, the command line with ETABS forces, and the web app."""
import csv
import io
from pathlib import Path

import pytest

import main as cli
from beamcheck.checks import NG, Options, check_span
from beamcheck.io_csv import SPAN_OPTIONAL, SPAN_REQUIRED, read_spans, read_table, write_spans
from beamcheck.model import TOP, BarGroup, Demand
from beamcheck.units import KGF_CM, SI

pytest.importorskip("matplotlib")
pytest.importorskip("reportlab")
from beamcheck import plots, report_pdf  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "smf_two_spans"
FILES = {name: EXAMPLE / f"{name}.csv" for name in ("spans", "bars", "stirrups", "demands", "splices")}


def example():
    spans, errors = read_spans(FILES["spans"], FILES["bars"], FILES["stirrups"], FILES["demands"],
                               splices_csv=FILES["splices"])
    assert not errors
    return [check_span(s) for s in spans]


def lines(ax):
    return [l for l in ax.get_lines() if len(l.get_xdata())]


def test_figures_show_the_data(make_span):
    rep = check_span(make_span(demands=(Demand(0.0, 40.0, 150.0, 120.0), Demand(3000.0, mu_pos=90.0, vu=30.0))))
    ax = plots.shear(rep).axes[0]
    capacity = [l for l in lines(ax) if l.get_label() == "_child0" or len(set(l.get_ydata())) == 1]
    assert capacity, "phi Vn steps are drawn"
    assert max(ax.get_ylim()) >= rep.capacity.ve["left"]
    ax = plots.flexure(rep).axes[0]
    assert ax.get_ylim()[0] < 0 < ax.get_ylim()[1]
    assert any(l.get_label() == "Mu from analysis" for l in ax.get_lines())
    assert plots.elevation(rep.span).axes


def test_shear_plot_shades_the_pieces_that_fail():
    ng = next(r for r in example() if r.status == NG)
    assert plots.shear(ng).axes[0].collections, "pieces with Ve > phi Vn are shaded"


def test_figures_in_other_units_and_without_gravity(make_span):
    rep = check_span(make_span(w_dead=None, w_live=None))
    ax = plots.shear(rep, KGF_CM).axes[0]
    assert "tf" in ax.get_ylabel()
    assert any("no gravity load" in t.get_text() for t in ax.texts)
    assert "tf.m" in plots.flexure(rep, KGF_CM).axes[0].get_ylabel()


def test_elevation_marks_missing_ends_and_gaps(make_span):
    span = make_span(bars=(BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, "bottom", x_end=5000.0)), stirrups=())
    ax = plots.elevation(span).axes[0]
    assert any(t.get_text() == "?" for t in ax.texts)
    assert any(p.get_hatch() == "xx" for p in ax.patches)


def test_pdf_reports():
    reports = example()
    summary = report_pdf.summary(reports, {"X": "bad input"}, meta={"Spans file": "spans.csv"})
    detailed = report_pdf.detailed(reports, KGF_CM)
    for pdf in (summary, detailed):
        assert pdf.startswith(b"%PDF") and pdf.rstrip().endswith(b"%%EOF")
    assert detailed.count(b"/Type /Page\n") + detailed.count(b"/Type /Page ") >= 2 or len(detailed) > len(summary)
    assert report_pdf.detailed([]).startswith(b"%PDF")


def test_spans_file_round_trip(tmp_path):
    spans, _ = read_spans(FILES["spans"], FILES["bars"], FILES["stirrups"])
    buf = io.StringIO()
    write_spans(buf, spans, KGF_CM)
    (tmp_path / "spans.csv").write_text(buf.getvalue(), encoding="utf-8")
    again = read_table(tmp_path / "spans.csv", SPAN_REQUIRED, SPAN_OPTIONAL, KGF_CM)
    assert [row["span_id"] for row in again] == [s.id for s in spans]
    for span, row in zip(spans, again):
        for name in ("ln", "bw", "fc", "w_dead", "c1_left", "first_hoop_left", "d_agg"):
            assert row[name] == pytest.approx(getattr(span, name), rel=1e-5)
    assert "vg_left" not in again[0]                          # unused columns are left out


def test_cli_with_etabs_forces_and_pdf(tmp_path, capsys):
    args = ["--spans", FILES["spans"], "--bars", FILES["bars"], "--stirrups", FILES["stirrups"], "--splices",
            FILES["splices"], "--etabs", EXAMPLE / "etabs_forces.csv", "--etabs-map", EXAMPLE / "etabs_map.csv",
            "--gravity-combo", "G", "--pdf", "--pdf-spans", "ng", "--outdir", tmp_path]
    assert cli.main([str(a) for a in args]) == 0
    assert "Vg from 'G' in 2" in capsys.readouterr().out
    summary = {r["span_id"]: r for r in csv.DictReader(open(tmp_path / "summary.csv", encoding="utf-8"))}
    assert (summary["B1"]["status"], summary["B2"]["status"]) == ("OK", "NG")
    assert float(summary["B1"]["vg_left_kN"]) == pytest.approx(189.0, abs=0.01)    # same as w ln / 2 in the example
    for name in ("summary.pdf", "spans.pdf", "demands_etabs.csv", "spans_etabs.csv"):
        assert (tmp_path / name).stat().st_size > 0


def test_cli_etabs_errors(tmp_path, capsys):
    base = ["--spans", FILES["spans"], "--bars", FILES["bars"], "--stirrups", FILES["stirrups"], "--outdir", tmp_path]
    assert cli.main([str(a) for a in base + ["--etabs", EXAMPLE / "etabs_forces.csv"]]) == 1
    assert "go together" in capsys.readouterr().err
    bad = base + ["--etabs", EXAMPLE / "etabs_forces.csv", "--etabs-map", EXAMPLE / "etabs_map.csv", "--gravity-combo", "X"]
    assert cli.main([str(a) for a in bad]) == 1
    assert "not in the ETABS table" in capsys.readouterr().err


def test_options_are_hashable():
    assert hash(Options()) == hash(Options())


def test_app_with_the_example():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(Path(cli.__file__).parent / "app.py"), default_timeout=120).run()
    assert not at.exception
    assert [(m.label, m.value) for m in at.metric][:3] == [("Spans", "2"), ("OK", "1"), ("NG", "1")]
    span = next(s for s in at.selectbox if s.label == "Span")
    span.set_value("B2").run()
    assert not at.exception
    assert any("B2" in m.value and "SMF" in m.value for m in at.markdown)


def test_app_run_with_etabs():
    pytest.importorskip("streamlit")
    import app
    files = tuple((n, FILES[n].read_bytes()) for n in ("spans", "bars", "stirrups", "splices"))
    args = ((EXAMPLE / "etabs_forces.csv").read_bytes(), "etabs_forces.csv", (EXAMPLE / "etabs_map.csv").read_bytes(),
            "kN-m", ("U1", "U2"), (), "G", False, True)
    reports, errors, imported = app.run(files, "si", Options(), args)
    assert not errors and set(imported.gravity) == {"B1", "B2"}
    assert {r.span.id: r.status for r in reports} == {"B1": "OK", "B2": "NG"}
    assert app.table_of(reports, errors).shape[0] == 2
