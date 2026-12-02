"""Import of ETABS beam forces. The tables are built here with closed-form values, never taken from a project."""
import io

import pytest

from beamcheck import etabs
from beamcheck.model import BOTTOM, TOP, BarGroup, InputError

HEADER = "Story,Beam,Unique Name,Output Case,Case Type,Station,P,V2,V3,T,M2,M3"


def table(rows, units_row=True, title=True):
    lines = (["TABLE:  Element Forces - Beams"] if title else []) + [HEADER]
    if units_row:
        lines.append(",,,,,m,kN,kN,kN,kN-m,kN-m,kN-m")
    return "\n".join(lines + rows) + "\n"


def beam(story="L2", label="B1", unique="10", combo="ENV", w=20.0, length=6.6, face=0.3, step=0.3):
    """A fixed-end beam between joint centres: V = w (L/2 - s), M = w s (L - s)/2 - w L^2/12, at stations s (m)."""
    rows, s = [], 0.0
    while s <= length + 1e-9:
        v = w * (length / 2 - s)
        m = w * s * (length - s) / 2 - w * length ** 2 / 12
        rows.append(f"{story},{label},{unique},{combo},Combination,{s:.3f},0,{-v:.4f},0,0,0,{m:.4f}")
        s += step
    return rows


@pytest.fixture
def span(make_span):
    """ln = 6000 mm between faces 300 mm from the joints, so ETABS stations 0.3 to 6.3 m are inside it."""
    return make_span(c1_left=600.0, c1_right=600.0, w_dead=None, w_live=None, sds=None, vg_left=1.0, vg_right=1.0)


def test_units_row_and_title_are_read():
    t = etabs.read_forces(table(beam()))
    assert t.units == "kN-m" and t.combos == ["ENV"] and len(t.rows) == 23
    assert etabs.read_forces(table(beam(), units_row=False, title=False)).units is None


@pytest.mark.parametrize("moment, name", [("tonf-m", "tonf-m"), ("kgf-cm", "kgf-cm"), ("kip-ft", "kip-ft"), ("lb-in", None)])
def test_unit_sets(moment, name):
    text = table(beam()).replace("kN-m,kN-m,kN-m", f"x,x,{moment}")
    assert etabs.read_forces(text).units == name


def test_stations_become_x_from_the_left_face(span):
    imp = etabs.convert(etabs.read_forces(table(beam())), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m",
                        ["ENV"])
    xs = [d.x for d in imp.demands["S1"]]
    assert xs[0] == pytest.approx(0.0) and xs[-1] == pytest.approx(6000.0) and len(xs) == 21
    face = imp.demands["S1"][0]
    assert face.vu == pytest.approx(20.0 * 3.0)                    # w (L/2 - 0.3)
    m = 20.0 * 0.3 * 6.3 / 2 - 20.0 * 6.6 ** 2 / 12               # negative at the face
    assert (face.mu_neg, face.mu_pos) == (pytest.approx(-m), pytest.approx(0.0))
    mid = next(d for d in imp.demands["S1"] if d.x == pytest.approx(3000.0))
    assert mid.mu_pos == pytest.approx(20.0 * 3.3 * 3.3 / 2 - 20.0 * 6.6 ** 2 / 12)
    assert not imp.warnings


def test_face_station_and_reverse(span):
    rows = beam(length=6.6)
    one = etabs.convert(etabs.read_forces(table(rows)), [etabs.MapRow("S1", "L2", "B1", face_station=0.6)],
                        {"S1": span}, "kN-m", ["ENV"])
    # station 0.6 m is now x = 0: the shear there is w (3.3 - 0.6)
    assert (one.demands["S1"][0].x, one.demands["S1"][0].vu) == (pytest.approx(0.0), pytest.approx(54.0))
    assert one.demands["S1"][-1].x == pytest.approx(6000.0)
    back = etabs.convert(etabs.read_forces(table(rows)), [etabs.MapRow("S1", "L2", "B1", reverse=True)],
                         {"S1": span}, "kN-m", ["ENV"])
    assert back.demands["S1"][0].vu == pytest.approx(60.0)


def test_unique_name_and_units(span):
    text = table(beam(w=20.0 / 9.80665)).replace("kN-m,kN-m,kN-m", "tonf-m,tonf-m,tonf-m")
    imp = etabs.convert(etabs.read_forces(text), [etabs.MapRow("S1", "L2", unique="10")], {"S1": span}, "tonf-m", ["ENV"])
    assert imp.demands["S1"][0].vu == pytest.approx(60.0)


def test_envelope_e_doubled_and_gravity(span):
    rows = beam(combo="ENV", w=20.0) + beam(combo="ENV", w=30.0) + beam(combo="2E", w=50.0) + beam(combo="G", w=10.0)
    imp = etabs.convert(etabs.read_forces(table(rows)), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m",
                        ["ENV"], ["2E"], "G")
    face = imp.demands["S1"][0]
    assert (face.vu, face.vu_2e) == (pytest.approx(90.0), pytest.approx(150.0))
    assert imp.gravity["S1"] == (pytest.approx(30.0), pytest.approx(30.0))
    new = imp.apply([span])[0]
    assert (new.vg_left, new.vg_right, new.demands) == (pytest.approx(30.0), pytest.approx(30.0), imp.demands["S1"])
    assert imp.apply([span], use_gravity=False)[0].vg_left == 1.0


def test_gravity_is_interpolated_between_stations(span):
    rows = beam(combo="G", w=10.0, step=0.4)                      # stations 0.0, 0.4, ...: none at 0.3 m
    imp = etabs.convert(etabs.read_forces(table(rows)), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m", [],
                        gravity_combo="G")
    assert imp.gravity["S1"] == (pytest.approx(30.0), pytest.approx(30.0))


def test_positive_end_moments_under_gravity_are_flagged(span):
    rows = [r.rsplit(",", 1)[0] + "," + str(-float(r.rsplit(",", 1)[1])) for r in beam(combo="G")]
    text = table(rows)
    imp = etabs.convert(etabs.read_forces(text), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m", [], (), "G")
    assert any("sign of M3" in w for w in imp.warnings)
    flipped = etabs.convert(etabs.read_forces(text), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m", [], (),
                            "G", flip_moment=True)
    assert not any("sign of M3" in w for w in flipped.warnings)


def test_a_span_split_in_two_objects(span):
    left = [r for r in beam(label="B1") if float(r.split(",")[5]) <= 3.3 + 1e-9]
    right = [r.replace(",B1,", ",B2,").replace(f",{r.split(',')[5]},", f",{float(r.split(',')[5]) - 3.3:.3f},")
             for r in beam() if float(r.split(",")[5]) >= 3.3 - 1e-9]
    mapping = [etabs.MapRow("S1", "L2", "B1", face_station=0.3), etabs.MapRow("S1", "L2", "B2", face_station=-3.0)]
    imp = etabs.convert(etabs.read_forces(table(left + right)), mapping, {"S1": span}, "kN-m", ["ENV"])
    assert imp.demands["S1"][-1].x == pytest.approx(6000.0) and imp.demands["S1"][-1].vu == pytest.approx(60.0)


def test_missing_data_is_reported(span, make_span):
    mapping = [etabs.MapRow("S1", "L2", "B9"), etabs.MapRow("NOPE", "L2", "B1")]
    imp = etabs.convert(etabs.read_forces(table(beam())), mapping, {"S1": span}, "kN-m", ["ENV"])
    assert any("no ETABS rows" in w for w in imp.warnings) and any("no such span" in w for w in imp.warnings)
    with pytest.raises(InputError, match="face_station"):
        etabs.convert(etabs.read_forces(table(beam())), [etabs.MapRow("S1", "L2", "B1")],
                      {"S1": make_span()}, "kN-m", ["ENV"])
    with pytest.raises(InputError, match="not in the ETABS table"):
        etabs.convert(etabs.read_forces(table(beam())), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m", ["X"])
    with pytest.raises(InputError, match="Unknown ETABS units"):
        etabs.convert(etabs.read_forces(table(beam())), [], {"S1": span}, "kN-cm", ["ENV"])


@pytest.mark.parametrize("text, message", [
    ("a,b\n1,2\n", "Element Forces - Beams"),
    (HEADER + "\n", "no data rows"),
    (HEADER + "\nL2,B1,10,ENV,Comb,abc,0,1,0,0,0,1\n", "Station is not a number"),
])
def test_bad_tables(text, message):
    with pytest.raises(InputError, match=message):
        etabs.read_forces(text)


@pytest.mark.parametrize("text, message", [
    ("span_id,story\nS1,L2\n", "columns"),
    ("span_id,story,beam,color\nS1,L2,B1,red\n", "columns"),
    ("span_id,story,beam,reverse\nS1,L2,B1,maybe\n", "yes or no"),
    ("span_id,story,beam\nS1,,B1\n", "give span_id"),
    ("span_id,story,beam\n", "no rows"),
])
def test_bad_maps(text, message):
    with pytest.raises(InputError, match=message):
        etabs.read_map(text)


def test_map_and_tab_separated_paste():
    rows = etabs.read_map("span_id,story,beam,face_station,reverse\nS1,L2,B1,0.3,yes\n")
    assert rows == [etabs.MapRow("S1", "L2", "B1", "", 0.3, True)]
    pasted = table(beam(), title=False).replace(",", "\t")
    assert len(etabs.read_forces(pasted).rows) == 23


def test_xlsx_export(span):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = etabs.SHEET
    for line in table(beam()).splitlines():
        sheet.append([float(c) if c.replace(".", "").replace("-", "").isdigit() else c for c in line.split(",")])
    buf = io.BytesIO()
    book.save(buf)
    t = etabs.read_forces(buf.getvalue(), "forces.xlsx")
    assert t.units == "kN-m" and len(t.rows) == 23


def test_written_demands_round_trip(span, tmp_path):
    from beamcheck.io_csv import read_table, DEMAND_OPTIONAL, DEMAND_REQUIRED
    from beamcheck.units import KGF_CM
    imp = etabs.convert(etabs.read_forces(table(beam())), [etabs.MapRow("S1", "L2", "B1")], {"S1": span}, "kN-m",
                        ["ENV"])
    buf = io.StringIO()
    etabs.write_demands(buf, imp, KGF_CM)
    path = tmp_path / "demands.csv"
    path.write_text(buf.getvalue(), encoding="utf-8")
    rows = read_table(path, DEMAND_REQUIRED, DEMAND_OPTIONAL, KGF_CM)
    assert rows[0]["vu"] == pytest.approx(60.0, rel=1e-3) and rows[-1]["x"] == pytest.approx(6000.0)
