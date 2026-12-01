"""Rules that change with the frame type: IMF, OMF and beams outside the seismic system."""
import math

import pytest

from beamcheck import materials as mat
from beamcheck import shear as sh
from beamcheck.checks import NG, NO_DATA, OK, check_span
from beamcheck.flexure import strength_at
from beamcheck.model import BOTTOM, HOOK, THROUGH, TOP, BarGroup, Demand, StirrupZone

A20 = math.pi * 100.0


def find(report, check, text=""):
    return [r for r in report.results if r.check == check and text in r.location]


def states(report, check, text=""):
    return {r.status for r in find(report, check, text)}


def one_zone(s=100.0, legs=2, closed=True, db=10.0):
    return (StirrupZone(0.0, None, db, legs, s, closed),)


def test_names_are_not_case_sensitive(make_span):
    assert make_span(frame_type="imf").rules.name == "IMF"


@pytest.mark.parametrize("frame, fc, fy, fyt", [
    ("SMF", 21.0, 550.0, 550.0), ("IMF", 17.0, 550.0, 420.0), ("OMF", 17.0, 550.0, 420.0),
    ("GRAVITY", 21.0, 550.0, 420.0), ("GRAVITY_ELASTIC", 17.0, 690.0, 420.0),
])
def test_material_limits(make_span, frame, fc, fy, fyt):
    ok = check_span(make_span(frame_type=frame, fc=fc, fy=fy, fyt=fyt))
    assert states(ok, "fc_min") == states(ok, "fy_max") == states(ok, "fyt_max") == {OK}
    bad = check_span(make_span(frame_type=frame, fc=fc - 0.5, fy=fy + 1.0, fyt=fyt + 1.0))
    assert states(bad, "fc_min") == states(bad, "fy_max") == states(bad, "fyt_max") == {NG}


def test_stirrups_above_420_do_not_add_strength_outside_smf(make_span):
    for frame, used in (("SMF", 550.0), ("IMF", 420.0)):
        span = make_span(frame_type=frame, fyt=690.0)
        piece = sh.pieces(span)[0]
        assert sh.piece_strength(span, piece).vs == pytest.approx(2 * math.pi * 25.0 * used * 540.0 / 100.0 / 1000.0)


def test_smf_geometry_and_hooks_only_apply_to_smf(make_span):
    for frame in ("IMF", "OMF", "GRAVITY", "GRAVITY_ELASTIC"):
        report = check_span(make_span(frame_type=frame))
        for check in ("clear_span", "width", "overhang", "seismic_hooks", "joint_depth_bar"):
            assert find(report, check) == [], (frame, check)


# ---------------------------------------------------------------- IMF
def test_imf_uses_mn_and_keeps_vc(make_span):
    span = make_span(frame_type="IMF")
    cap = sh.capacity_shear(span, compression_steel=False)

    def mn(n):
        tension = n * A20 * 420.0
        return tension * (540.0 - tension / (2.0 * 0.85 * 28.0 * 300.0)) / 1e6

    assert cap.vp["L"] == pytest.approx((mn(4) + mn(3)) / 6.0, rel=1e-6)
    assert sh.vc_is_zero(span, cap) == {"left": False, "right": False}


@pytest.mark.parametrize("vu_2e, status", [(None, NO_DATA), (100.0, OK), (400.0, NG)])
def test_imf_alternative_with_twice_the_earthquake(make_span, vu_2e, status):
    """One leg pair of 6 mm every 130 mm is not enough for the shear from Mn."""
    demands = () if vu_2e is None else tuple(Demand(x, vu_2e=vu_2e) for x in (0.0, 3000.0, 6000.0))
    report = check_span(make_span(frame_type="IMF", stirrups=one_zone(130.0, db=6.0), demands=demands,
                                  w_dead=40.0, w_live=20.0))
    assert status in states(report, "shear_capacity", "x = 0-1200")
    assert len(states(report, "shear_capacity", "x = 0-1200")) == 1


def test_imf_takes_the_lesser_shear(make_span):
    span = make_span(frame_type="IMF", demands=tuple(Demand(x, vu_2e=900.0) for x in (0.0, 3000.0, 6000.0)))
    cap = sh.capacity_shear(span)
    ve = cap.ve["left"]
    assert sh.design_bounds(span, cap, sh.pieces(span)[0]) == (pytest.approx(ve), pytest.approx(ve))


@pytest.mark.parametrize("bars, s, limit", [
    ((20.0, 10.0), 100.0, 135.0),    # d/4
    ((14.0, 10.0), 100.0, 112.0),    # 8 db
    ((20.0, 5.0), 100.0, 120.0),     # 24 dst
])
def test_imf_hoops(make_span, bars, s, limit):
    db, dst = bars
    y = 60.0
    span = make_span(frame_type="IMF", stirrups=one_zone(s, db=dst),
                     bars=(BarGroup(4, db, TOP, y=y), BarGroup(4, db, BOTTOM, y=y)))
    assert find(check_span(span), "stirrup_spacing", "2h")[0].capacity == pytest.approx(limit)


def test_imf_hoops_are_at_most_300_mm(make_span):
    bars = (BarGroup(6, 40.0, TOP), BarGroup(6, 40.0, BOTTOM))
    span = make_span(frame_type="IMF", h=1500.0, bw=600.0, stirrups=one_zone(100.0, db=14.0), bars=bars)
    assert find(check_span(span), "stirrup_spacing", "2h")[0].capacity == pytest.approx(300.0)


def test_imf_hoops_type_first_hoop_and_d_over_2(make_span):
    report = check_span(make_span(frame_type="IMF", stirrups=one_zone(271.0, closed=False), first_hoop_left=51.0))
    assert states(report, "closed_hoops") == {NG}
    assert states(report, "first_hoop", "left") == {NG}
    assert {r.status for r in find(report, "stirrup_spacing") if "2h" not in r.location} == {NG}


@pytest.mark.parametrize("bottom, face, status", [(2, 5, OK), (2, 7, NG)])
def test_imf_positive_moment_is_a_third(make_span, bottom, face, status):
    bars = (BarGroup(face, 20.0, TOP), BarGroup(bottom, 20.0, BOTTOM))
    report = check_span(make_span(frame_type="IMF", bw=400.0, bars=bars))
    assert states(report, "positive_at_face") == {status}


def test_imf_strength_along_the_span_is_a_fifth(make_span):
    def span(top_db):
        return make_span(frame_type="IMF", bw=400.0, bars=(
            BarGroup(2, top_db, TOP), BarGroup(7, 20.0, TOP, x_end=2500.0), BarGroup(7, 20.0, TOP, x_start=3500.0),
            BarGroup(4, 20.0, BOTTOM)))
    assert states(check_span(span(20.0)), "fifth_along_span", "top") == {OK}
    assert states(check_span(span(12.0)), "fifth_along_span", "top") == {NG}
    assert find(check_span(span(20.0)), "quarter_along_span") == []


# ---------------------------------------------------------------- bottom bars of IMF and OMF
@pytest.mark.parametrize("frame, article", [("IMF", "18.4.2.1"), ("OMF", "18.3.2")])
def test_a_quarter_of_the_bottom_bars_is_continuous(make_span, frame, article):
    def report(extra):
        bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM),
                BarGroup(extra, 20.0, BOTTOM, layer=2, x_start=1000.0, x_end=5000.0))
        return check_span(make_span(frame_type=frame, bars=bars))
    assert states(report(6), "bottom_quarter") == {OK}
    assert states(report(7), "bottom_quarter") == {NG}
    assert {r.article for r in find(report(6), "two_continuous_bars")} == {article}


@pytest.mark.parametrize("kind, embed, status", [
    (THROUGH, None, OK), (HOOK, 475.0, OK), (HOOK, 470.0, NG), (HOOK, None, NO_DATA), (None, None, NO_DATA)])
def test_bottom_bars_develop_1_25_fy_at_the_face(make_span, kind, embed, status):
    """1.25 x 378 = 472.5 mm."""
    bars = (BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, BOTTOM, start=kind, embed_start=embed))
    report = check_span(make_span(frame_type="OMF", bars=bars))
    assert states(report, "bottom_anchorage", "left") == {status}


# ---------------------------------------------------------------- OMF
def test_omf_has_no_capacity_shear_hoops_or_d_over_2(make_span):
    report = check_span(make_span(frame_type="OMF", stirrups=one_zone(250.0, closed=False)))
    for check in ("shear_capacity", "closed_hoops", "first_hoop", "stirrup_spacing", "rho_max", "positive_at_face"):
        assert find(report, check) == [], check


def omf(make_span, *demands, **changes):
    return check_span(make_span(frame_type="OMF", demands=tuple(Demand(x, vu=v) for x, v in demands), **changes))


def test_midspan_shear_does_not_prove_the_rest_of_the_span(make_span):
    """Without stirrups, the area check depends on the shear: the threshold is about 53 kN."""
    ends = ((0.0, 40.0), (3000.0, 10.0), (6000.0, 40.0))
    assert states(omf(make_span, *ends, stirrups=()), "av_min") == {OK}
    assert states(omf(make_span, (3000.0, 10.0), stirrups=()), "av_min") == {NO_DATA}
    high = omf(make_span, (0.0, 90.0), (3000.0, 10.0), (6000.0, 40.0), stirrups=())
    assert (states(high, "av_min", "x = 0-"), states(high, "av_min", "x = 3000-")) == ({NG}, {OK})


def test_the_closest_sections_bound_the_shear_of_a_piece(make_span):
    span = make_span(frame_type="OMF", demands=(Demand(0.0, vu=300.0), Demand(3000.0, vu=20.0), Demand(6000.0, vu=90.0)))
    middle = next(p for p in sh.pieces(span) if p.start == 1200.0)
    assert sh.analysis_bounds(span, middle, "vu") == (300.0, 20.0)
    last = sh.pieces(span)[-1]
    assert sh.analysis_bounds(span, last, "vu") == (90.0, 90.0)


def test_spacing_for_shear_uses_the_analysis(make_span):
    """Vs above 0.33 root(f'c) bw d = 283 kN halves the limit from 270 to 135 mm."""
    low = omf(make_span, (0.0, 100.0), (6000.0, 100.0), stirrups=one_zone(200.0))
    high = omf(make_span, (0.0, 400.0), (6000.0, 400.0), stirrups=one_zone(200.0))
    assert states(low, "stirrup_spacing_shear") == {OK}
    assert states(high, "stirrup_spacing_shear") == {NG}
    assert states(omf(make_span, stirrups=one_zone(200.0)), "stirrup_spacing_shear") == {NO_DATA}
    assert states(omf(make_span, stirrups=one_zone(271.0)), "stirrup_spacing_shear") == {NG}


@pytest.mark.parametrize("mu, status", [
    (None, NO_DATA),                 # unknown if analysis needs steel there
    (30.0, NO_DATA),                 # 9.6.1.3 is met at this section, but the rest of the span is unknown
    (100.0, NG),
])
def test_minimum_steel_only_where_analysis_needs_it(make_span, mu, status):
    """2 bars of 14 mm are 308 mm2, below the minimum of 543."""
    demands = () if mu is None else (Demand(3000.0, mu_pos=mu),)
    bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 14.0, BOTTOM))
    assert states(check_span(make_span(frame_type="OMF", bars=bars, demands=demands)), "as_min", "bottom") == {status}
    assert states(check_span(make_span(frame_type="OMF", bars=bars, demands=demands)), "as_min", "top") == {OK}
    assert states(check_span(make_span(frame_type="GRAVITY", bars=bars, demands=demands)), "as_min", "bottom") == {NG}


def test_minimum_steel_exception_is_four_thirds(make_span):
    bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 14.0, BOTTOM))
    phi_mn = strength_at(make_span(bars=bars), 3000.0, BOTTOM).phi_mn
    for mu, status in ((0.74 * phi_mn, NO_DATA), (0.76 * phi_mn, NG)):
        report = check_span(make_span(frame_type="OMF", bars=bars, demands=(Demand(3000.0, mu_pos=mu),)))
        assert states(report, "as_min", "bottom") == {status}


# ---------------------------------------------------------------- gravity beams
def test_gravity_beam_that_yields_needs_capacity_shear_but_no_hoops(make_span):
    span = make_span(frame_type="GRAVITY")
    smf = sh.capacity_shear(make_span())
    cap = sh.capacity_shear(span)
    assert cap.vp == smf.vp
    assert sh.vc_is_zero(span, cap) == {"left": True, "right": True}
    report = check_span(span)
    assert find(report, "shear_capacity") and not find(report, "closed_hoops") and not find(report, "first_hoop")
    assert states(report, "rho_max") == {OK}


@pytest.mark.parametrize("frame", ["GRAVITY", "GRAVITY_ELASTIC"])
def test_gravity_beams_need_stirrups_at_d_over_2(make_span, frame):
    for s, status in ((270.0, OK), (271.0, NG)):
        report = check_span(make_span(frame_type=frame, stirrups=one_zone(s)))
        assert states(report, "stirrup_spacing") == {status}
    assert NG in states(check_span(make_span(frame_type=frame, stirrups=())), "stirrup_spacing")


def test_elastic_gravity_beam_has_no_capacity_shear(make_span):
    assert find(check_span(make_span(frame_type="GRAVITY_ELASTIC")), "shear_capacity") == []


@pytest.mark.parametrize("frame, expected", [("SMF", {NO_DATA}), ("IMF", {NO_DATA}), ("OMF", set()), ("GRAVITY", {NO_DATA})])
def test_high_axial_load(make_span, frame, expected):
    assert states(check_span(make_span(frame_type=frame, pu=505.0)), "axial_hoops") == expected


def test_minimum_concrete_strength_constants():
    assert (mat.FC_MIN, mat.FC_MIN_SMF) == (17.0, 21.0)
