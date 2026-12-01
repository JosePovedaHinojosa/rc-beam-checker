"""Capacity design shear and one-way shear strength."""
import math

import pytest

from beamcheck import materials as mat
from beamcheck import shear as sh
from beamcheck.checks import NG, NO_DATA, OK, check_span
from beamcheck.model import BOTTOM, TOP, BarGroup, StirrupZone

A20 = math.pi * 100.0


def singly_mpr(n, b=300.0, d=540.0, fc=28.0, fy=420.0):
    tension = n * A20 * 1.25 * fy
    return tension * (d - tension / (0.85 * fc * b) / 2.0) / 1e6


def unequal(make_span, **changes):
    """Top: 3 bars plus 3 more at the left face. Bottom: 3 bars plus 1 more at the right face."""
    bars = (BarGroup(3, 20.0, TOP), BarGroup(3, 20.0, TOP, x_end=2000.0),
            BarGroup(3, 20.0, BOTTOM), BarGroup(1, 20.0, BOTTOM, x_start=4000.0))
    return make_span(bars=bars, **changes)


def test_each_sway_pairs_its_own_moments(make_span):
    cap = sh.capacity_shear(unequal(make_span), compression_steel=False)
    assert cap.mpr["left_neg"] == pytest.approx(singly_mpr(6), rel=1e-6)
    assert cap.mpr["right_pos"] == pytest.approx(singly_mpr(4), rel=1e-6)
    assert cap.vp["L"] == pytest.approx((singly_mpr(6) + singly_mpr(4)) / 6.0, rel=1e-6)
    assert cap.vp["R"] == pytest.approx((singly_mpr(3) + singly_mpr(3)) / 6.0, rel=1e-6)
    assert cap.vp["L"] > cap.vp["R"]
    vg = ((1.2 + 0.2) * 10.0 + 5.0) * 6.0 / 2.0             # 57 kN
    assert cap.ve["left"] == pytest.approx(vg + cap.vp["L"])
    # at the right face gravity adds to sway R, not to the larger sway L
    assert cap.ve["right"] == pytest.approx(max(vg + cap.vp["R"], abs(-vg + cap.vp["L"])))
    assert cap.ve["right"] < vg + cap.vp["L"]


def test_shear_diagram_is_linear_under_line_load(make_span):
    cap = sh.capacity_shear(make_span())
    assert cap.gravity.at(0.0) == pytest.approx(57.0)
    assert cap.gravity.at(1500.0) == pytest.approx(28.5)
    assert cap.gravity.at(3000.0) == pytest.approx(0.0)
    assert cap.gravity.at(6000.0) == pytest.approx(-57.0)


def test_load_factors(make_span):
    assert sh.capacity_shear(make_span(f_live=0.5)).gravity.left == pytest.approx((14.0 + 2.5) * 3.0)
    assert sh.capacity_shear(make_span(w_snow=2.0)).gravity.left == pytest.approx((14.0 + 5.0 + 0.4) * 3.0)
    assert sh.capacity_shear(make_span(sds=0.0)).gravity.left == pytest.approx((12.0 + 5.0) * 3.0)


def test_given_vg_stays_constant_up_to_midspan(make_span):
    span = make_span(w_dead=None, w_live=None, sds=None, vg_left=100.0, vg_right=80.0)
    gravity = sh.capacity_shear(span).gravity
    assert (gravity.at(0.0), gravity.at(2999.0), gravity.at(3000.0, -1)) == (100.0, 100.0, 100.0)
    assert (gravity.at(3000.0, +1), gravity.at(6000.0)) == (-80.0, -80.0)


@pytest.mark.parametrize("missing", ["w_dead", "w_live", "sds"])
def test_missing_gravity_data_is_not_ok(make_span, missing):
    changes = {"w_dead": None, "w_live": None} if missing == "w_dead" else {missing: None}
    report = check_span(make_span(**changes))
    shear = [r for r in report.results if r.check == "shear_capacity"]
    assert [r.status for r in shear] == [NO_DATA]
    assert report.status != OK


def test_vc_is_zero_only_when_the_earthquake_part_governs(make_span):
    light, heavy = make_span(), make_span(w_dead=60.0, w_live=30.0)
    assert sh.vc_is_zero(light, sh.capacity_shear(light)) == {"left": True, "right": True}
    assert sh.vc_is_zero(heavy, sh.capacity_shear(heavy)) == {"left": False, "right": False}


def test_axial_compression_keeps_vc(make_span):
    limit = 300.0 * 600.0 * 28.0 / 20.0 / 1000.0            # Ag f'c / 20 = 252 kN
    for pu, expected in ((limit - 1.0, True), (limit, False), (None, True), (-50.0, True)):
        span = make_span(pu=pu)
        assert sh.vc_is_zero(span, sh.capacity_shear(span))["left"] is expected


def test_capacity_in_the_hinge_by_hand(make_span):
    span = make_span()
    report = check_span(span)
    first = next(r for r in report.results if r.check == "shear_capacity")
    vs = 2 * math.pi * 25.0 * 420.0 * 540.0 / 100.0 / 1000.0
    assert first.capacity == pytest.approx(0.75 * vs)       # Vc = 0
    assert first.demand == pytest.approx(report.capacity.ve["left"])
    middle = [r for r in report.results if r.check == "shear_capacity" and "2h" not in r.location]
    vc = 0.17 * math.sqrt(28.0) * 300.0 * 540.0 / 1000.0
    assert middle[0].capacity == pytest.approx(0.75 * (vc + vs / 2.0))
    assert middle[0].demand == pytest.approx(57.0 * (1.0 - 1200.0 / 3000.0) + max(report.capacity.vp.values()))


def test_a_weak_zone_away_from_the_face_is_found(make_span):
    zones = (StirrupZone(0.0, 1200.0, 10.0, 4, 75.0, True), StirrupZone(1200.0, 4800.0, 6.0, 2, 270.0, False),
             StirrupZone(4800.0, None, 10.0, 4, 75.0, True))
    bars = (BarGroup(6, 20.0, TOP), BarGroup(6, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars, stirrups=zones))
    shear = [r for r in report.results if r.check == "shear_capacity"]
    assert [r.status for r in shear if "2h" in r.location] == [OK, OK]
    assert {r.status for r in shear if "2h" not in r.location} == {NG}
    assert "need s <=" in report.worst("shear_capacity").message


def test_a_zone_that_crosses_2h_is_split(make_span):
    span = make_span(stirrups=(StirrupZone(0.0, None, 10.0, 2, 100.0, True),))
    assert [(p.start, p.end, p.hinge) for p in sh.pieces(span)] == [
        (0.0, 1200.0, True), (1200.0, 3000.0, False), (3000.0, 4800.0, False), (4800.0, 6000.0, True)]


def test_overlapping_hinge_regions_cover_a_short_span(make_span):
    span = make_span(ln=2200.0, stirrups=(StirrupZone(0.0, None, 10.0, 2, 100.0, True),))
    assert all(p.hinge for p in sh.pieces(span))
    assert "left+right" in {p.region for p in sh.pieces(span)}


def test_gap_without_stirrups_is_ng(make_span):
    zones = (StirrupZone(0.0, 1200.0, 10.0, 2, 100.0, True), StirrupZone(4800.0, None, 10.0, 2, 100.0, True))
    report = check_span(make_span(stirrups=zones))
    gap = [r for r in report.results if r.check == "stirrup_spacing" and "2h" not in r.location]
    assert gap and all(r.status == NG for r in gap)


def test_section_limit(make_span):
    bars = (BarGroup(8, 25.0, TOP), BarGroup(8, 25.0, BOTTOM))
    zones = (StirrupZone(0.0, None, 12.0, 4, 75.0, True),)
    report = check_span(make_span(ln=2500.0, bars=bars, stirrups=zones))
    limit = report.worst("section_limit")
    d = 600.0 - (40.0 + 12.0 + 12.5)
    assert limit.capacity == pytest.approx(0.75 * 0.66 * math.sqrt(28.0) * 300.0 * d / 1000.0)
    assert limit.status == NG


def test_shear_uses_the_smaller_depth_of_the_two_faces(make_span):
    bars = (BarGroup(3, 20.0, TOP), BarGroup(3, 20.0, TOP, layer=2), BarGroup(4, 20.0, BOTTOM))
    span = make_span(bars=bars)
    assert sh.shear_depth(span, 0.0, 1200.0) == pytest.approx(600.0 - (60.0 + 105.0) / 2.0)


def test_vc_equations_and_limits():
    root, area = math.sqrt(28.0), 300.0 * 540.0
    assert mat.vc_nominal(28.0, 1.0, 300.0, 540.0, 0.01, True) == pytest.approx(0.17 * root * area)
    lam_s = math.sqrt(2.0 / (1.0 + 540.0 / 250.0))
    assert mat.vc_nominal(28.0, 1.0, 300.0, 540.0, 0.01, False) == pytest.approx(
        0.66 * lam_s * 0.01 ** (1 / 3) * root * area)
    assert mat.vc_nominal(28.0, 1.0, 300.0, 540.0, 1e-6, False) == pytest.approx(0.083 * root * area)
    assert mat.size_effect(200.0) == 1.0


def test_vc_caps_the_concrete_strength_without_minimum_stirrups():
    assert mat.vc_nominal(100.0, 1.0, 300.0, 540.0, 0.01, True) == pytest.approx(0.17 * 10.0 * 300.0 * 540.0)
    assert mat.vc_nominal(100.0, 1.0, 300.0, 540.0, 0.01, False) == pytest.approx(
        mat.vc_nominal(8.3 ** 2, 1.0, 300.0, 540.0, 0.01, False))


def test_si_threshold_keeps_the_0_083_factor():
    """The SI edition omits it in 9.6.3.1. Equation (a) of Vc is about twice this threshold."""
    threshold = mat.av_min_threshold(28.0, 1.0, 300.0, 540.0)
    assert threshold == pytest.approx(0.083 * math.sqrt(28.0) * 300.0 * 540.0)
    assert threshold < mat.vc_nominal(28.0, 1.0, 300.0, 540.0, 0.01, True)


def test_spacing_limits_for_shear():
    low = 0.33 * math.sqrt(28.0) * 300.0 * 540.0
    assert mat.s_max_shear(low, 28.0, 300.0, 540.0) == 270.0
    assert mat.s_max_shear(low + 1.0, 28.0, 300.0, 540.0) == 135.0
    assert mat.s_max_shear(low, 28.0, 300.0, 1500.0) == 600.0
