"""Development, splices, anchorage and bar layout. Expected values are worked out by hand.

The base beam has f'c = 28 MPa (root 5.2915), fy = 420 MPa, 20 mm bars and stirrups above the minimum, so:
- Table 25.4.2.3 gives 420 / (1.7 x 5.2915) x 20 = 933.8 mm for bottom bars, and 1.3 times that for top bars.
- Eq. (25.4.2.4a) gives 641.4 mm for the 3 bottom bars: they are 90 mm apart, so cb = 45 mm and cb / db = 2.25.
"""
import math

import pytest

from beamcheck import development as dev
from beamcheck import materials as mat
from beamcheck.anchorage import clear_spacing, developed_fraction, straight_length
from beamcheck.checks import NG, NO_DATA, OK, WARN, Options, check_span
from beamcheck.flexure import strength_at
from beamcheck.model import BOTTOM, HOOK, STRAIGHT, THROUGH, TOP, BarGroup, Demand, InputError, Splice, StirrupZone

ROOT = math.sqrt(28.0)
TABLE = 420.0 / (1.7 * ROOT) * 20.0
LD = 420.0 / (1.1 * ROOT * 2.25) * 20.0


def find(report, check, text=""):
    return [r for r in report.results if r.check == check and text in r.location]


def states(report, check, text=""):
    return {r.status for r in find(report, check, text)}


# ---------------------------------------------------------------- lengths
def test_straight_bars(make_span):
    span = make_span()
    top, bottom = span.bars
    assert (TABLE, LD) == (pytest.approx(933.8, abs=0.1), pytest.approx(641.4, abs=0.1))
    assert straight_length(span, bottom) == pytest.approx(LD)
    assert straight_length(span, bottom, 1.25) == pytest.approx(1.25 * LD)
    # 4 top bars, 60 mm apart: cb / db = 1.5, so the table is shorter
    assert straight_length(span, top) == pytest.approx(1.3 * TABLE)
    assert dev.ld_table(span, top, 40.0, True) == pytest.approx(1.3 * TABLE)


@pytest.mark.parametrize("db, clear, cb", [
    (25.0, 30.0, 27.5),              # half of the spacing
    (25.0, 500.0, 62.5),             # 50 mm of cover plus half a bar: 2.5 db governs
    (32.0, 500.0, 66.0),             # cover, below 2.5 db
    (16.0, 500.0, 40.0),             # 2.5 db, with psi_s = 0.8
])
def test_general_equation(make_span, db, clear, cb):
    size = 0.8 if db < 19.5 else 1.0
    expected = 420.0 * size / (1.1 * ROOT * cb / db) * db
    assert dev.ld_equation(make_span(), BarGroup(2, db, BOTTOM), clear) == pytest.approx(expected)


def test_side_cover_counts_for_bars_with_a_given_position(make_span):
    bar = BarGroup(2, 40.0, BOTTOM, y=150.0)
    assert dev.ld_equation(make_span(), bar, 500.0) == pytest.approx(420.0 / (1.1 * ROOT * 70.0 / 40.0) * 40.0)


def test_the_shorter_length_is_used(make_span):
    """With stirrups and clear = db, the table assumes 1.5 for a confinement term that is only 1.0 without Ktr."""
    span, bar = make_span(), BarGroup(2, 25.0, BOTTOM)
    assert dev.ld_straight(span, bar, 25.0, True) == pytest.approx(dev.ld_table(span, bar, 25.0, True))
    assert dev.ld_straight(span, bar, 100.0, True) == pytest.approx(dev.ld_equation(span, bar, 100.0))


@pytest.mark.parametrize("db, clear, ties, factor", [
    (16.0, 20.0, True, 2.1), (16.0, 20.0, False, 1.4), (16.0, 32.0, False, 2.1),
    (25.0, 30.0, True, 1.7), (25.0, 30.0, False, 1.1), (25.0, 20.0, True, 1.1),
])
def test_factors_of_table_25_4_2_3(make_span, db, clear, ties, factor):
    bar = BarGroup(2, db, BOTTOM)
    assert dev.ld_table(make_span(), bar, clear, ties) == pytest.approx(420.0 / (factor * ROOT) * db)


def test_small_cover_uses_the_other_cases(make_span):
    bar = BarGroup(2, 25.0, BOTTOM, y=30.0)                  # 17.5 mm of cover
    assert dev.ld_table(make_span(), bar, 100.0, True) == pytest.approx(420.0 / (1.1 * ROOT) * 25.0)


def test_casting_position_needs_more_than_300_mm_of_concrete_below(make_span):
    assert dev.psi_t(make_span(h=370.0), BarGroup(2, 20.0, TOP)) == 1.0           # 370 - 60 - 10 = 300
    assert dev.psi_t(make_span(h=371.0), BarGroup(2, 20.0, TOP)) == 1.3


def test_high_strength_factor_and_concrete_limit(make_span):
    assert [dev.psi_g(fy) for fy in (420.0, 550.0, 690.0)] == [1.0, 1.15, 1.3]
    strong = make_span(fc=100.0)
    assert dev.ldh(strong, strong.bars[0]) == pytest.approx(420.0 / (4.2 * 8.3) * 20.0)


def test_stirrups_must_reach_the_minimum_along_the_whole_span(make_span):
    assert dev.tie_steel_ok(make_span(), 0.25)
    assert not dev.tie_steel_ok(make_span(), 0.80)           # 2 legs of 10 mm every 200 mm: 0.785 mm2/mm
    gap = (StirrupZone(0.0, 2000.0, 10.0, 2, 100.0), StirrupZone(2500.0, None, 10.0, 2, 100.0))
    assert not dev.tie_steel_ok(make_span(stirrups=gap), 0.25)
    late = (StirrupZone(500.0, None, 10.0, 2, 100.0),)
    assert not dev.tie_steel_ok(make_span(stirrups=late), 0.25)


def test_hooks_use_the_corrected_coefficient(make_span):
    """50 sqrt(psi) is 4.15 sqrt(MPa). The 21 printed in the SI edition would give a hook five times shorter."""
    converted = 50.0 * math.sqrt(1.0 / 0.006894757) * 0.006894757
    assert converted == pytest.approx(4.15, abs=0.01)
    # the same rounding as in 18.8.5.1, where 65 in psi units is 5.4 in SI units
    assert 65.0 * converted / 50.0 == pytest.approx(5.4, abs=0.01)
    span = make_span()
    assert dev.ldh(span, span.bars[0]) == pytest.approx(420.0 / (4.2 * ROOT) * 20.0)            # 378 mm
    assert dev.ldh(span, BarGroup(2, 32.0, TOP)) == pytest.approx(1.15 * 420.0 / (4.2 * ROOT) * 32.0)
    assert dev.ldh_joint(span, span.bars[0]) == pytest.approx(420.0 * 20.0 / (5.4 * ROOT))       # 294 mm
    assert dev.ld_joint(span, span.bars[0]) == pytest.approx(3.25 * 420.0 * 20.0 / (5.4 * ROOT))
    assert dev.ld_joint(span, span.bars[1]) == pytest.approx(2.50 * 420.0 * 20.0 / (5.4 * ROOT))


def test_minimum_lengths(make_span):
    weak = make_span(fy=100.0)
    assert dev.ldh(weak, BarGroup(2, 12.0, TOP)) == 150.0
    assert dev.ldh(weak, BarGroup(2, 25.0, TOP)) == 200.0    # 8 db
    assert dev.ld_min(200.0) == 300.0
    assert (dev.lap_length(1000.0, False), dev.lap_length(1000.0, True)) == (1300.0, 1000.0)
    assert dev.lap_length(200.0, False) == 300.0             # 1.3 ld, not 1.3 x 300


# ---------------------------------------------------------------- partial development
def test_a_bar_develops_linearly_from_its_end(make_span):
    bar = BarGroup(2, 20.0, BOTTOM, x_start=1000.0, x_end=5000.0)
    span = make_span(bars=(BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), bar))
    ld = straight_length(span, bar)
    for x, expected in ((900.0, 0.0), (1000.0, 0.0), (1000.0 + ld / 4.0, 0.25), (3000.0, 1.0), (5000.0 - ld / 2.0, 0.5)):
        assert developed_fraction(span, bar, x) == pytest.approx(expected)


def test_a_cut_off_bar_must_extend_past_where_it_is_needed(make_span):
    """9.7.3.3: the greater of d = 540 mm and 12 db = 240 mm."""
    bar = BarGroup(2, 20.0, BOTTOM, x_end=5000.0)
    span = make_span(bars=(BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), bar))
    assert developed_fraction(span, bar, 4461.0, shifted=True) == 0.0
    assert developed_fraction(span, bar, 4459.0, shifted=True) == pytest.approx(541.0 / straight_length(span, bar))
    assert developed_fraction(span, bar, 4461.0) > 0.5


def test_flexure_uses_the_developed_steel(make_span):
    """Mn of 2 full bars plus 2 bars at half of fy, from a closed-form solution."""
    extra = BarGroup(2, 20.0, BOTTOM, x_end=3000.0)
    span = make_span(bars=(BarGroup(2, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), extra))
    x = 3000.0 - straight_length(span, extra) / 2.0
    tension = 3.0 * math.pi * 100.0 * 420.0
    expected = tension * (540.0 - tension / (2.0 * 0.85 * 28.0 * 300.0)) / 1e6
    got = strength_at(span, x, BOTTOM, compression_steel=False, developed=True).mn
    assert got == pytest.approx(expected, rel=1e-4)
    assert strength_at(span, 3000.0, TOP).mn > 0


def test_flexure_check_loses_the_cut_off_bar(make_span):
    bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), BarGroup(2, 20.0, BOTTOM, x_start=1500.0, x_end=4500.0))
    for x, status in ((3000.0, OK), (4400.0, NG)):           # 2 bars give about 123 kN.m and 4 give about 240
        report = check_span(make_span(bars=bars, demands=(Demand(x, mu_pos=180.0),)))
        assert states(report, "flexure", "bottom") == {status}


def test_no_developed_steel_means_no_strength(make_span):
    bars = (BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, BOTTOM, x_end=3000.0), BarGroup(3, 20.0, BOTTOM, x_start=3000.0))
    span = make_span(bars=bars)
    assert strength_at(span, 3000.0, BOTTOM, developed=True).mn == 0.0
    # bars that meet end to end are not continuous, and the full-bar strength would miss it
    assert states(check_span(span), "quarter_along_span", "bottom") == {NG}


def test_poor_anchorage_reduces_what_is_provided_but_not_what_is_required(make_span):
    def span(embed_bottom, embed_top):
        return make_span(bars=(
            BarGroup(4, 20.0, TOP, start=HOOK, embed_start=embed_top),
            BarGroup(3, 20.0, BOTTOM, start=HOOK, embed_start=embed_bottom)))

    def row(s):
        return find(check_span(s), "positive_at_face", "left")[0]

    good, short_bottom, short_top = row(span(400.0, 400.0)), row(span(100.0, 400.0)), row(span(400.0, 100.0))
    assert (good.status, short_bottom.status) == (OK, NG)    # 100 / 294 of three bars
    assert short_top.demand == pytest.approx(good.demand)


def test_hooks_in_a_special_joint_use_18_8_5(make_span):
    bars = tuple(BarGroup(n, 20.0, f, start=HOOK, embed_start=300.0) for n, f in ((4, TOP), (3, BOTTOM)))
    assert developed_fraction(make_span(bars=bars), bars[0], 0.0) == 1.0                  # 300 > 294
    gravity = make_span(bars=bars, frame_type="OMF")
    assert developed_fraction(gravity, bars[0], 0.0) == pytest.approx(300.0 / dev.ldh(gravity, bars[0]))


def test_missing_end_data_counts_in_full_but_is_reported(make_span):
    span = make_span()
    assert developed_fraction(span, span.bars[0], 0.0) == 1.0
    assert states(check_span(span), "support_anchorage") == {NO_DATA}


# ---------------------------------------------------------------- supports
@pytest.mark.parametrize("embed, anchorage, far", [
    (450.0, OK, OK),
    (448.0, OK, NG),                 # anchored, but it stops before the far face of the core
    (290.0, NG, NG),
])
def test_hook_at_an_exterior_joint(make_span, embed, anchorage, far):
    bars = (BarGroup(4, 20.0, TOP, start=HOOK, embed_start=embed), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars, c1_left=500.0, core_cover_left=50.0))
    assert states(report, "support_anchorage", "top, left") == {anchorage}
    assert states(report, "far_face_of_core", "top, left") == {far}


def test_far_face_needs_the_joint_data(make_span):
    bars = (BarGroup(4, 20.0, TOP, start=HOOK, embed_start=450.0), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars, c1_left=500.0))
    assert states(report, "support_anchorage", "top, left") == {OK, NO_DATA}


@pytest.mark.parametrize("embed, status", [(950.0, NG), (960.0, OK)])
def test_straight_top_bar_in_a_joint_needs_3_25_ldh(make_span, embed, status):
    bars = (BarGroup(4, 20.0, TOP, start=STRAIGHT, embed_start=embed), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars, c1_left=1050.0, core_cover_left=50.0))     # 3.25 x 294 = 955.5
    assert status in states(report, "support_anchorage", "top, left")


@pytest.mark.parametrize("fy, c1, status", [(420.0, 400.0, OK), (420.0, 399.0, NG), (550.0, 520.0, OK), (550.0, 519.0, NG)])
def test_bars_through_the_joint(make_span, fy, c1, status):
    bars = (BarGroup(4, 20.0, TOP, start=THROUGH), BarGroup(3, 20.0, BOTTOM))
    report = check_span(make_span(bars=bars, fy=fy, c1_left=c1))
    assert states(report, "joint_depth_bar", "top, left") == {status}


def test_joint_depth_is_at_least_half_the_beam(make_span):
    bars = (BarGroup(4, 12.0, TOP, start=THROUGH), BarGroup(4, 12.0, BOTTOM))
    for c1, status in ((300.0, OK), (299.0, NG)):
        assert states(check_span(make_span(bars=bars, c1_left=c1)), "joint_depth_beam") == {status}
    assert NO_DATA in states(check_span(make_span(bars=bars)), "support_anchorage", "top, left")


def test_bars_longer_than_the_stock_length_get_a_warning(make_span):
    bars = (BarGroup(4, 20.0, TOP, length=12500.0), BarGroup(3, 20.0, BOTTOM, length=12000.0))
    span = make_span(bars=bars)
    assert states(check_span(span, Options(max_bar_length=12000.0)), "bar_length") == {WARN}
    assert states(check_span(span, Options(max_bar_length=12000.0)), "bar_length", "bottom") == set()
    assert states(check_span(span), "bar_length") == set()


# ---------------------------------------------------------------- lap splices
def spliced(make_span, start=2300.0, length=1250.0, declared=None, class_a=False, s=100.0, closed=True):
    """Three bottom bars lapped with three more. The pairs are 60 mm apart, so the table governs: 1.3 ld = 1214 mm."""
    end = start + length
    bars = (BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, BOTTOM, x_end=end), BarGroup(3, 20.0, BOTTOM, x_start=start))
    lo, hi = declared or (start, end)
    return make_span(bars=bars, stirrups=(StirrupZone(0.0, None, 10.0, 2, s, closed),),
                     splices=(Splice(BOTTOM, 20.0, lo, hi, class_a=class_a),))


def test_lapped_bars_share_one_position(make_span):
    span = spliced(make_span)
    # 200 mm between stirrup legs, 6 bars in 3 positions
    assert clear_spacing(span, 3000.0, BOTTOM, 1) == pytest.approx((200.0 - 120.0) / 2.0)
    assert clear_spacing(span, 1000.0, BOTTOM, 1) == pytest.approx((200.0 - 60.0) / 2.0)


@pytest.mark.parametrize("length, class_a, status", [
    (1215.0, False, OK), (1210.0, False, NO_DATA), (752.0, False, NO_DATA), (749.0, False, NG),
    (940.0, True, OK), (930.0, True, NO_DATA), (578.0, True, NO_DATA), (576.0, True, NG)])
def test_splice_length(make_span, length, class_a, status):
    """Between 1.3 x 577.3 = 750.4 mm (confinement term of 2.5) and 1214 mm, it depends on Ktr."""
    report = check_span(spliced(make_span, length=length, class_a=class_a))
    assert states(report, "splice_length") == {status}


@pytest.mark.parametrize("declared, status", [
    ((2300.0, 3550.0), OK),
    ((2309.0, 3541.0), OK),
    ((2200.0, 3550.0), NO_DATA),     # a longer length than the real overlap is not accepted
    ((2300.0, 3600.0), NO_DATA),
])
def test_the_declared_splice_must_match_the_bars(make_span, declared, status):
    assert states(check_span(spliced(make_span, declared=declared)), "splice_length") == {status}


def test_a_splice_needs_two_bars(make_span):
    report = check_span(make_span(splices=(Splice(BOTTOM, 20.0, 2300.0, 3600.0),)))
    assert states(report, "splice_length") == {NO_DATA}


def test_a_bar_cut_within_the_splice_is_not_part_of_it(make_span):
    span = spliced(make_span)
    other = BarGroup(1, 20.0, BOTTOM, x_end=2800.0)
    mixed = make_span(bars=span.bars + (other,), stirrups=span.stirrups, splices=span.splices)
    assert find(check_span(mixed), "splice_length")[0].capacity == pytest.approx(1250.0)
    assert clear_spacing(mixed, 2500.0, BOTTOM, 1) == pytest.approx((200.0 - 140.0) / 3.0)
    # 9.7.3.3 applies to the cut bar but not to the lapped ones
    assert developed_fraction(mixed, other, 2700.0, shifted=True) == 0.0
    assert developed_fraction(mixed, span.bars[1], 3450.0, shifted=True) > 0.0
    assert developed_fraction(mixed, span.bars[2], 2400.0, shifted=True) > 0.0


def test_the_larger_bar_governs_the_splice(make_span):
    span = spliced(make_span)
    bigger = make_span(bars=span.bars, splices=(Splice(BOTTOM, 36.0, 2300.0, 3550.0),))
    # 1.3 x 420 / (1.1 x 5.2915 x 2.5) x 36 = 1351 mm, above the 1250 mm provided
    row = find(check_span(bigger), "splice_length")[0]
    assert (row.status, row.demand) == (NG, pytest.approx(1350.8, abs=0.1))


@pytest.mark.parametrize("start, status", [(1200.0, OK), (1190.0, NG)])
def test_splice_outside_2h(make_span, start, status):
    assert states(check_span(spliced(make_span, start=start)), "splice_location") == {status}


def test_splice_inside_the_joint(make_span):
    span = make_span(splices=(Splice(BOTTOM, 20.0, -400.0, 900.0),))
    assert states(check_span(span), "splice_location") == {NG}


@pytest.mark.parametrize("s, closed, spacing, hoops", [
    (100.0, True, OK, set()), (101.0, True, NG, set()), (100.0, False, OK, {NG}), (100.0, None, OK, {NO_DATA})])
def test_hoops_over_the_splice(make_span, s, closed, spacing, hoops):
    report = check_span(spliced(make_span, s=s, closed=closed))
    assert states(report, "splice_hoops") == {spacing}
    assert states(report, "splice_closed_hoops") == hoops


def test_a_shallow_beam_needs_hoops_at_d_over_4(make_span):
    span = spliced(make_span)
    shallow = make_span(h=400.0, bars=span.bars, stirrups=span.stirrups, splices=span.splices)
    assert find(check_span(shallow), "splice_hoops")[0].capacity == pytest.approx(85.0)


def test_no_lap_splices_above_36_mm(make_span):
    for db, status in ((36.0, OK), (43.0, NG)):
        span = make_span(splices=(Splice(BOTTOM, db, 2300.0, 3600.0),))
        assert states(check_span(span), "splice_bar_size") == {status}


def test_other_frames_have_no_splice_location_rule(make_span):
    span = spliced(make_span, start=300.0)
    other = make_span(frame_type="OMF", bars=span.bars, stirrups=span.stirrups, splices=span.splices)
    assert find(check_span(other), "splice_location") == find(check_span(other), "splice_hoops") == []


# ---------------------------------------------------------------- bar layout
@pytest.mark.parametrize("n, d_agg, limit, status", [
    (5, 18.0, 25.0, OK),             # (200 - 100) / 4 = 25 mm
    (6, 18.0, 25.0, NG),             # (200 - 120) / 5 = 16 mm
    (5, 19.0, 4.0 / 3.0 * 19.0, NG),
])
def test_clear_spacing(make_span, n, d_agg, limit, status):
    row = find(check_span(make_span(bars=(BarGroup(n, 20.0, TOP), BarGroup(3, 20.0, BOTTOM)), d_agg=d_agg)),
               "bar_spacing", "top")[0]
    assert (row.status, row.demand) == (status, pytest.approx(limit))


def test_clear_spacing_is_at_least_db(make_span):
    bars = (BarGroup(4, 32.0, TOP), BarGroup(3, 20.0, BOTTOM))                  # (200 - 128) / 3 = 24 mm
    assert find(check_span(make_span(bars=bars, d_agg=19.0)), "bar_spacing", "top")[0].demand == 32.0


def test_unknown_aggregate_size_is_reported(make_span):
    assert states(check_span(make_span()), "bar_spacing", "top") == {OK, NO_DATA}
    assert states(check_span(make_span(d_agg=19.0)), "bar_spacing", "top") == {OK}


@pytest.mark.parametrize("gap, status", [(25.0, OK), (24.0, NG)])
def test_spacing_between_layers(make_span, gap, status):
    layers = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, TOP, layer=2), BarGroup(3, 20.0, BOTTOM))
    assert states(check_span(make_span(bars=layers, layer_gap=gap)), "layer_spacing") == {status}
    given = (BarGroup(4, 20.0, TOP, y=60.0), BarGroup(2, 20.0, TOP, layer=2, y=80.0 + gap), BarGroup(3, 20.0, BOTTOM))
    assert states(check_span(make_span(bars=given)), "layer_spacing") == {status}


def test_crack_control(make_span):
    assert mat.s_max_crack(420.0, 50.0) == pytest.approx(255.0)                # 380 - 2.5 x 50
    assert mat.s_max_crack(420.0, 20.0) == pytest.approx(300.0)
    for bw, status in ((374.0, OK), (376.0, NG)):                              # bw - 100 - 20
        span = make_span(bw=bw, bars=(BarGroup(2, 20.0, TOP), BarGroup(3, 20.0, BOTTOM)))
        assert states(check_span(span), "crack_spacing", "top") == {status}


def test_one_bar_is_checked_against_the_width(make_span):
    span = make_span(bars=(BarGroup(1, 20.0, TOP), BarGroup(3, 20.0, BOTTOM)))
    assert states(check_span(span), "crack_spacing", "top") == {NG}            # 300 > 255


@pytest.mark.parametrize("h, skin, expected", [(900.0, None, set()), (901.0, None, {NO_DATA}), (901.0, 250.0, {OK}),
                                               (901.0, 260.0, {NG})])
def test_skin_steel(make_span, h, skin, expected):
    assert states(check_span(make_span(h=h, skin_spacing=skin)), "skin_steel") == expected


# ---------------------------------------------------------------- stirrup legs
def test_leg_spacing(make_span):
    def span(bw, legs, leg_spacing):
        return make_span(bw=bw, stirrups=(StirrupZone(0.0, None, 10.0, legs, 100.0, True, leg_spacing=leg_spacing),))
    assert states(check_span(span(300.0, 2, 210.0)), "leg_spacing") == {OK}
    assert states(check_span(span(300.0, 2, None)), "leg_spacing") == {NO_DATA}
    # 600 - 80 - 10 = 510 mm between two legs: NG within 2h by 18.6.4.2 even without the real distance
    wide = check_span(span(600.0, 2, None))
    assert states(wide, "leg_spacing", "2h") == {NG}
    assert {r.capacity for r in find(wide, "leg_spacing", "2h")} == {350.0}
    assert {r.status for r in find(wide, "leg_spacing") if "2h" not in r.location} == {NO_DATA}


def test_leg_spacing_is_halved_under_high_shear(make_span):
    root = math.sqrt(28.0)
    limit = 0.33 * root * 300.0 * 540.0
    assert mat.s_max_legs(limit, 28.0, 300.0, 540.0) == 540.0
    assert mat.s_max_legs(limit * 1.001, 28.0, 300.0, 540.0) == 270.0
    assert (mat.s_max_legs(0.0, 28.0, 300.0, 900.0), mat.s_max_legs(1e9, 28.0, 300.0, 900.0)) == (600.0, 300.0)


@pytest.mark.parametrize("hooks, status", [(True, OK), (False, NG), (None, NO_DATA)])
def test_seismic_hooks_outside_2h(make_span, hooks, status):
    zones = (StirrupZone(0.0, 1200.0, 10.0, 2, 100.0, True), StirrupZone(1200.0, 4800.0, 10.0, 2, 200.0, False, hooks),
             StirrupZone(4800.0, None, 10.0, 2, 100.0, True))
    report = check_span(make_span(stirrups=zones))
    assert [r.status for r in find(report, "seismic_hooks")] == [status]


# ---------------------------------------------------------------- input
@pytest.mark.parametrize("bar, message", [
    (BarGroup(3, 20.0, BOTTOM, start="bent"), "bar start must be one of"),
    (BarGroup(3, 20.0, BOTTOM, x_end=3000.0, end=HOOK), "only apply to bars that reach"),
    (BarGroup(3, 20.0, BOTTOM, start=THROUGH, embed_start=300.0), "needs a hook or straight"),
    (BarGroup(3, 20.0, BOTTOM, start=HOOK, embed_start=-1.0), "cannot be negative"),
    (BarGroup(3, 20.0, BOTTOM, length=0.0), "length must be"),
])
def test_bad_bar_ends_are_rejected(make_span, bar, message):
    with pytest.raises(InputError, match=message):
        make_span(bars=(BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, BOTTOM), bar))


def test_bad_splices_are_rejected(make_span):
    for splice in (Splice("side", 20.0, 0.0, 10.0), Splice(TOP, 20.0, 10.0, 10.0), Splice(TOP, 0.0, 0.0, 10.0)):
        with pytest.raises(InputError, match="splice"):
            make_span(splices=(splice,))


def test_flexure_check_applies_9_7_3_3(make_span):
    """500 mm from the cut-off, the bars develop about half of fy, but d = 540 mm is not met and they do not count."""
    bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, BOTTOM), BarGroup(2, 20.0, BOTTOM, x_start=1500.0, x_end=4500.0))
    span = make_span(bars=bars, demands=(Demand(4000.0, mu_pos=150.0),))
    assert strength_at(span, 4002.0, BOTTOM, developed=True).phi_mn > 150.0
    assert states(check_span(span), "flexure", "bottom") == {NG}


def test_the_tightest_stretch_sets_the_length(make_span):
    """Between x = 2000 and 4000 mm there are 8 bars, 40 / 7 = 5.7 mm apart, so the 'other cases' factor applies."""
    long = BarGroup(3, 20.0, BOTTOM)
    span = make_span(bars=(BarGroup(4, 20.0, TOP), long, BarGroup(5, 20.0, BOTTOM, x_start=2000.0, x_end=4000.0)))
    assert straight_length(span, long) == pytest.approx(420.0 / (1.1 * ROOT) * 20.0)


def test_bars_that_only_fit_stacked_are_not_reported_as_ng(make_span):
    """5 + 5 lapped bars of 20 mm in 200 mm: 0 mm apart side by side, and 25 mm apart one over the other."""
    def span(n):
        bars = (BarGroup(4, 20.0, TOP), BarGroup(n, 20.0, BOTTOM, x_end=4000.0), BarGroup(n, 20.0, BOTTOM, x_start=2000.0))
        return make_span(bars=bars, d_agg=18.0, splices=(Splice(BOTTOM, 20.0, 2000.0, 4000.0),))
    assert clear_spacing(span(5), 3000.0, BOTTOM, 1) == pytest.approx(0.0)
    assert clear_spacing(span(5), 3000.0, BOTTOM, 1, stacked=True) == pytest.approx(25.0)
    # outside the splice the 5 bars are 25 mm apart, which complies
    assert states(check_span(span(5)), "bar_spacing", "bottom") == {OK, NO_DATA}
    assert states(check_span(span(6)), "bar_spacing", "bottom") == {NG}


def test_grade_550_needs_a_minimum_ktr(make_span):
    assert states(check_span(make_span(fy=549.0)), "development_grade_550") == set()
    assert states(check_span(make_span(fy=550.0)), "development_grade_550") == {NO_DATA}
