"""Shared builder: a 300x600 beam that every test changes as needed."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from beamcheck.model import BOTTOM, TOP, BarGroup, Span, StirrupZone  # noqa: E402


@pytest.fixture
def make_span():
    def build(**changes):
        data = dict(
            id="S1", ln=6000.0, bw=300.0, h=600.0, cover=40.0, fc=28.0, fy=420.0, fyt=420.0,
            bars=(BarGroup(4, 20.0, TOP), BarGroup(3, 20.0, BOTTOM)),
            stirrups=(StirrupZone(0.0, 1200.0, 10.0, 2, 100.0, True), StirrupZone(1200.0, 4800.0, 10.0, 2, 200.0, False),
                      StirrupZone(4800.0, None, 10.0, 2, 100.0, True)),
            w_dead=10.0, w_live=5.0, sds=1.0,
            overhang_left=0.0, overhang_right=0.0, first_hoop_left=50.0, first_hoop_right=50.0,
        )
        data.update(changes)
        return Span(**data)
    return build
