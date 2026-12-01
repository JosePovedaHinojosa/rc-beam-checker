"""Flexural strength against closed-form solutions written here, not taken from the engine."""
import math

import pytest

from beamcheck import materials as mat
from beamcheck.flexure import Layer, effective_depth, layers_for, section_strength, strength_at
from beamcheck.model import BOTTOM, TOP, BarGroup, InputError


def singly(area, d, b, fc, fy):
    a = area * fy / (0.85 * fc * b)
    return area * fy * (d - a / 2.0) / 1e6, a


@pytest.mark.parametrize("factor", [1.0, 1.25])
def test_singly_reinforced_matches_closed_form(factor):
    expected, a = singly(1500.0, 540.0, 300.0, 35.0, factor * 420.0)
    got = section_strength([Layer(1500.0, 540.0, 420.0, 20.0)], 300.0, 600.0, 35.0, 420.0, factor=factor)
    assert got.mn == pytest.approx(expected, rel=1e-6)
    assert got.a == pytest.approx(a, rel=1e-6)
    assert got.c == pytest.approx(a / 0.80, rel=1e-6)      # beta1 = 0.80 for 35 MPa


def test_mpr_is_less_than_1_25_mn():
    layer = [Layer(1500.0, 540.0, 420.0, 20.0)]
    mn = section_strength(layer, 300.0, 600.0, 28.0, 420.0).mn
    mpr = section_strength(layer, 300.0, 600.0, 28.0, 420.0, factor=1.25).mn
    assert mn < mpr < 1.25 * mn


def test_doubly_reinforced_with_elastic_compression_steel():
    b, h, d, dp, fc, fy, area, area_c = 300.0, 600.0, 540.0, 60.0, 28.0, 420.0, 2500.0, 1000.0
    # 0.85 fc b beta1 c + As' (600 (c - d')/c - 0.85 fc) = As fy  ->  quadratic in c
    qa = 0.85 * fc * b * 0.85
    qb = area_c * (600.0 - 0.85 * fc) - area * fy
    qc = -600.0 * area_c * dp
    c = (-qb + math.sqrt(qb * qb - 4.0 * qa * qc)) / (2.0 * qa)
    fs = 600.0 * (c - dp) / c
    assert 0 < fs < fy and 0.85 * c > dp + 10.0             # elastic steel, fully covered by the block
    a = 0.85 * c
    expected = (0.85 * fc * b * a * (d - a / 2.0) + area_c * (fs - 0.85 * fc) * (d - dp)) / 1e6
    got = section_strength([Layer(area, d, fy, 20.0), Layer(area_c, dp, fy, 20.0)], b, h, fc, fy)
    assert got.c == pytest.approx(c, rel=1e-6)
    assert got.mn == pytest.approx(expected, rel=1e-6)


def test_compression_steel_can_be_ignored():
    layers = [Layer(2500.0, 540.0, 420.0, 20.0), Layer(1000.0, 60.0, 420.0, 20.0)]
    expected, _ = singly(2500.0, 540.0, 300.0, 28.0, 420.0)
    got = section_strength(layers, 300.0, 600.0, 28.0, 420.0, compression_steel=False)
    assert got.mn == pytest.approx(expected, rel=1e-6)


def test_t_section_with_the_block_in_the_web():
    bw, bf, hf, fc, fy, area, d = 300.0, 600.0, 80.0, 28.0, 420.0, 4500.0, 620.0
    flange = 0.85 * fc * (bf - bw) * hf
    a = (area * fy - flange) / (0.85 * fc * bw)
    assert a > hf
    expected = (flange * (d - hf / 2.0) + (area * fy - flange) * (d - a / 2.0)) / 1e6
    got = section_strength([Layer(area, d, fy, 25.0)], bw, 700.0, fc, fy, bf=bf, hf=hf)
    assert got.mn == pytest.approx(expected, rel=1e-6)


def test_flange_only_helps_positive_moment(make_span):
    plain, flanged = make_span(), make_span(bf=900.0, hf=150.0)
    assert strength_at(flanged, 0.0, TOP).mn == strength_at(plain, 0.0, TOP).mn
    assert strength_at(flanged, 0.0, BOTTOM).mn > strength_at(plain, 0.0, BOTTOM).mn


def test_layers_are_measured_from_the_compression_face(make_span):
    span = make_span()                                      # centers at 40 + 10 + 10 = 60 mm
    depths = {round(lay.area): lay.depth for lay in layers_for(span, 0.0, TOP)}
    top, bottom = round(4 * math.pi * 100), round(3 * math.pi * 100)
    assert depths == {top: 540.0, bottom: 60.0}
    depths = {round(lay.area): lay.depth for lay in layers_for(span, 0.0, BOTTOM)}
    assert depths == {top: 60.0, bottom: 540.0}


def test_second_layer_clears_the_largest_bar_below(make_span):
    bars = (BarGroup(2, 25.0, TOP), BarGroup(1, 20.0, TOP), BarGroup(2, 20.0, TOP, layer=2), BarGroup(3, 20.0, BOTTOM))
    span = make_span(bars=bars)
    assert span.bar_y(bars[2]) == pytest.approx(40 + 10 + 25 + 25 + 10)
    areas = [b.area for b in bars[:3]]
    ys = [62.5, 60.0, 110.0]
    expected = 600.0 - sum(a * y for a, y in zip(areas, ys)) / sum(areas)
    assert effective_depth(span, 0.0, TOP) == pytest.approx(expected)


def test_slab_steel_is_optional_and_only_adds_negative_moment(make_span):
    span = make_span(slab_as=700.0, slab_fy=490.0, slab_y=75.0)
    for face, changes in ((TOP, True), (BOTTOM, False)):
        base = strength_at(span, 0.0, face, probable=True).mn
        with_slab = strength_at(span, 0.0, face, probable=True, include_slab=True).mn
        assert (with_slab > base) is changes
    with pytest.raises(InputError, match="slab_as"):
        strength_at(make_span(), 0.0, TOP, include_slab=True)
    with pytest.raises(InputError, match="slab_y"):
        strength_at(make_span(slab_as=700.0), 0.0, TOP, include_slab=True)


@pytest.mark.parametrize("fc, expected", [(21, 0.85), (28, 0.85), (35, 0.80), (42, 0.75), (55, 0.65), (70, 0.65)])
def test_beta1(fc, expected):
    assert mat.beta1(fc) == pytest.approx(expected)


def test_phi_between_compression_and_tension_control():
    assert mat.phi_flexure(0.002, 420.0) == 0.65
    assert mat.phi_flexure(0.0021 + 0.0015, 420.0) == pytest.approx(0.775)
    assert mat.phi_flexure(0.0051, 420.0) == pytest.approx(0.90)
