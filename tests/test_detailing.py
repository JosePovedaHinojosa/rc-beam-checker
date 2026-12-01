"""Geometry, longitudinal limits and stirrups: each check has a case that complies and one that does not."""
import pytest

from beamcheck import materials as mat
from beamcheck.checks import INCOMPLETE, NG, NO_DATA, OK, WARN, check_span
from beamcheck.model import BOTTOM, HOOK, THROUGH, TOP, BarGroup, Demand, StirrupZone


def find(report, check, text=""):
    return [r for r in report.results if r.check == check and text in r.location]


def states(report, check, text=""):
    return {r.status for r in find(report, check, text)}


def test_complete_span_is_ok(make_span):
    demands = (Demand(0.0, 40.0, 150.0, 120.0),)
    bars = (BarGroup(4, 20.0, TOP, start=THROUGH, end=HOOK, embed_end=450.0),
            BarGroup(3, 20.0, BOTTOM, start=THROUGH, end=HOOK, embed_end=450.0))
    zones = tuple(StirrupZone(a, b, 10.0, 2, s, closed, seismic_hooks=True, leg_spacing=210.0)
                  for a, b, s, closed in ((0.0, 1200.0, 100.0, True), (1200.0, 4800.0, 200.0, False),
                                          (4800.0, None, 100.0, True)))
    report = check_span(make_span(demands=demands, bars=bars, stirrups=zones, d_agg=19.0, c1_left=500.0,
                                  c1_right=500.0, core_cover_left=50.0, core_cover_right=50.0))
    assert report.status == OK, [r for r in report.results if r.status != OK]


def test_missing_data_makes_the_span_incomplete_not_ok(make_span):
    report = check_span(make_span())                        # no demands from analysis
    assert report.status == INCOMPLETE
    assert states(report, "flexure") == {NO_DATA}
    assert states(report, "shear_analysis") == {NO_DATA}


def test_ng_wins_over_missing_data(make_span):
    assert check_span(make_span(first_hoop_left=60.0)).status == NG


@pytest.mark.parametrize("first, status", [(50.0, OK), (51.0, NG), (None, NO_DATA)])
def test_first_hoop(make_span, first, status):
    assert states(check_span(make_span(first_hoop_left=first)), "first_hoop", "left") == {status}


def test_clear_span_and_deep_beam(make_span):
    one_zone = (StirrupZone(0.0, None, 10.0, 2, 100.0, True),)
    assert states(check_span(make_span(ln=2160.0, stirrups=one_zone)), "clear_span") == {OK}      # 4 x 540
    assert states(check_span(make_span(ln=2150.0, stirrups=one_zone)), "clear_span") == {NG}
    assert states(check_span(make_span(ln=2400.0, stirrups=one_zone)), "deep_beam") == {WARN}
    assert states(check_span(make_span(ln=2410.0, stirrups=one_zone)), "deep_beam") == set()


def test_width(make_span):
    assert states(check_span(make_span(bw=250.0)), "width") == {OK}
    assert states(check_span(make_span(bw=240.0)), "width") == {NG}
    assert find(check_span(make_span(h=900.0)), "width")[0].demand == pytest.approx(270.0)


@pytest.mark.parametrize("overhang, c1, c2, status", [
    (210.0, 300.0, 600.0, OK),       # 0.7 c1 governs, not 0.75 c1
    (211.0, 300.0, 600.0, NG),
    (250.0, 600.0, 250.0, OK),       # c2 governs
    (251.0, 600.0, 250.0, NG),
    (0.0, None, None, OK),
    (10.0, None, 600.0, NO_DATA),
    (None, 600.0, 600.0, NO_DATA),
])
def test_overhang(make_span, overhang, c1, c2, status):
    span = make_span(overhang_left=overhang, c1_left=c1, c2_left=c2)
    assert states(check_span(span), "overhang", "left") == {status}


def test_materials(make_span):
    assert states(check_span(make_span(fc=20.0)), "fc_min") == {NG}
    assert states(check_span(make_span(fy=560.0)), "fy_max") == {NG}
    assert states(check_span(make_span(fyt=560.0)), "fyt_max") == {NG}


def test_stirrup_strength_never_uses_more_than_the_limit():
    assert mat.vs_nominal(157.0, 690.0, 540.0, 100.0, 550.0) == mat.vs_nominal(157.0, 550.0, 540.0, 100.0, 550.0)


def test_two_continuous_bars(make_span):
    bars = (BarGroup(4, 20.0, TOP, x_end=2000.0), BarGroup(4, 20.0, TOP, x_start=4000.0), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars))
    assert states(report, "two_continuous_bars", "top") == {NG}
    assert states(report, "two_continuous_bars", "bottom") == {OK}
    assert states(report, "as_min", "top") == {NG}
    assert states(report, "quarter_along_span", "top") == {NG}


def test_minimum_and_maximum_steel(make_span):
    report = check_span(make_span())
    assert find(report, "as_min", "top")[0].demand == pytest.approx(1.4 / 420.0 * 300.0 * 540.0)
    assert mat.as_min(42.0, 420.0, 300.0, 540.0) == pytest.approx(0.25 * 42.0 ** 0.5 / 420.0 * 300.0 * 540.0)
    assert mat.as_min(28.0, 690.0, 300.0, 540.0) == mat.as_min(28.0, 550.0, 300.0, 540.0)
    heavy = (BarGroup(9, 25.0, TOP), BarGroup(9, 25.0, BOTTOM))         # rho = 0.027
    assert states(check_span(make_span(bars=heavy)), "rho_max", "top") == {NG}
    assert (mat.rho_max_smf(420.0), mat.rho_max_smf(550.0)) == (0.025, 0.020)


def test_positive_moment_at_the_face(make_span):
    good = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), BarGroup(1, 20.0, BOTTOM))
    bad = (BarGroup(6, 20.0, TOP), BarGroup(2, 20.0, BOTTOM))
    assert states(check_span(make_span(bars=good)), "positive_at_face") == {OK}
    assert states(check_span(make_span(bars=bad)), "positive_at_face") == {NG}


def test_positive_moment_is_checked_at_each_face(make_span):
    bars = (BarGroup(3, 20.0, TOP), BarGroup(4, 20.0, TOP, x_start=4000.0), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars))
    assert states(report, "positive_at_face", "left") == {OK}
    assert states(report, "positive_at_face", "right") == {NG}


@pytest.mark.parametrize("db, fy, limit", [
    (16.0, 420.0, 96.0),             # 6 db
    (16.0, 550.0, 80.0),             # 5 db
    (16.0, 500.0, 80.0),             # between grades: the stricter limit
    (25.0, 420.0, 134.375),          # d/4
])
def test_hoop_spacing_within_2h(make_span, db, fy, limit):
    bars = (BarGroup(4, db, TOP), BarGroup(4, db, BOTTOM))
    hinge = find(check_span(make_span(bars=bars, fy=fy)), "stirrup_spacing", "2h")[0]
    assert hinge.capacity == pytest.approx(limit)


def test_hoop_spacing_is_at_most_150_mm(make_span):
    bars = (BarGroup(4, 32.0, TOP), BarGroup(4, 32.0, BOTTOM))
    hinge = find(check_span(make_span(h=900.0, bars=bars)), "stirrup_spacing", "2h")[0]
    assert hinge.capacity == pytest.approx(150.0)


def test_hoop_spacing_uses_the_thinnest_bar_of_the_span(make_span):
    bars = (BarGroup(4, 25.0, TOP), BarGroup(2, 16.0, TOP, x_start=2500.0, x_end=3500.0), BarGroup(4, 25.0, BOTTOM))
    hinge = find(check_span(make_span(bars=bars)), "stirrup_spacing", "2h")[0]
    assert hinge.capacity == pytest.approx(96.0)


def test_spacing_outside_2h(make_span):
    for s, status in ((270.0, OK), (271.0, NG)):
        zones = (StirrupZone(0.0, 1200.0, 10.0, 2, 100.0, True), StirrupZone(1200.0, 4800.0, 10.0, 2, s, False),
                 StirrupZone(4800.0, None, 10.0, 2, 100.0, True))
        report = check_span(make_span(stirrups=zones))
        assert {r.status for r in find(report, "stirrup_spacing") if "2h" not in r.location} == {status}


@pytest.mark.parametrize("closed, status", [(True, OK), (False, NG), (None, NO_DATA)])
def test_closed_hoops_within_2h(make_span, closed, status):
    report = check_span(make_span(stirrups=(StirrupZone(0.0, None, 10.0, 2, 100.0, closed),)))
    assert states(report, "closed_hoops") == {status}


def test_demand_at_a_cut_off_uses_the_weaker_side(make_span):
    bars = (BarGroup(2, 20.0, TOP), BarGroup(4, 20.0, TOP, x_end=2000.0), BarGroup(3, 20.0, BOTTOM))
    at_cut = check_span(make_span(bars=bars, demands=(Demand(2000.0, mu_neg=200.0),)))
    before = check_span(make_span(bars=bars, demands=(Demand(800.0, mu_neg=200.0),)))
    assert states(at_cut, "flexure", "top") == {NG}
    assert states(before, "flexure", "top") == {OK}


def test_high_axial_load_is_reported_as_not_covered(make_span):
    limit = 300.0 * 600.0 * 28.0 / 10.0 / 1000.0
    assert states(check_span(make_span(pu=limit)), "axial_hoops") == set()
    assert states(check_span(make_span(pu=limit + 1.0)), "axial_hoops") == {NO_DATA}
