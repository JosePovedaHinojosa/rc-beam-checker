"""Inconsistent input is rejected with a clear message."""
import pytest

from beamcheck.model import BOTTOM, TOP, BarGroup, Demand, InputError, StirrupZone


@pytest.mark.parametrize("changes, message", [
    (dict(ln=0.0), "ln must be"),
    (dict(fc=float("nan")), "fc must be"),
    (dict(w_dead=-1.0), "w_dead cannot be negative"),
    (dict(frame_type="XYZ"), "is not one of SMF, IMF"),
    (dict(bf=900.0), "both bf and hf"),
    (dict(bf=200.0, hf=150.0), "flange needs"),
    (dict(bars=(BarGroup(4, 20.0, TOP),)), "no bottom bars"),
    (dict(bars=(BarGroup(4, 20.0, TOP), BarGroup(4, 20.0, BOTTOM), BarGroup(1, 20.0, "side"))), "'top' or 'bottom'"),
    (dict(bars=(BarGroup(4, 20.0, TOP, x_end=6500.0), BarGroup(4, 20.0, BOTTOM))), "does not fit in the span"),
    (dict(bars=(BarGroup(4, 20.0, TOP, x_start=3000.0, x_end=2000.0), BarGroup(4, 20.0, BOTTOM))), "does not fit"),
    (dict(bars=(BarGroup(4, 20.0, TOP, y=700.0), BarGroup(4, 20.0, BOTTOM))), "outside the section"),
    (dict(stirrups=(StirrupZone(0.0, 3000.0, 10.0, 2, 100.0), StirrupZone(2900.0, None, 10.0, 2, 100.0))), "overlap"),
    (dict(stirrups=(StirrupZone(0.0, None, 10.0, 1, 100.0),)), "at least 2 legs"),
    (dict(w_dead=None, w_live=None, vg_left=100.0), "Vg at both faces"),
    (dict(vg_left=100.0, vg_right=100.0), "not both"),
    (dict(demands=(Demand(7000.0, vu=10.0),)), "outside the span"),
])
def test_rejected(make_span, changes, message):
    with pytest.raises(InputError, match=message):
        make_span(**changes)


def test_zero_is_a_real_value(make_span):
    span = make_span(w_dead=0.0, w_live=0.0, sds=0.0, overhang_left=0.0)
    assert (span.w_dead, span.sds, span.overhang_left) == (0.0, 0.0, 0.0)


def test_negative_pu_is_tension(make_span):
    assert make_span(pu=-100.0).pu == -100.0


def test_intervals_follow_the_bars(make_span):
    bars = (BarGroup(4, 20.0, TOP), BarGroup(2, 20.0, TOP, x_end=2000.0), BarGroup(2, 20.0, TOP, x_start=4000.0),
            BarGroup(3, 20.0, BOTTOM))
    span = make_span(bars=bars)
    assert span.intervals() == [(0.0, 2000.0), (2000.0, 4000.0), (4000.0, 6000.0)]
    assert [sum(b.n for b in span.bars_at(x, TOP)) for x in (1000.0, 3000.0, 5000.0)] == [6, 4, 6]
