"""Input and output units. The engine always works in SI.

Bar and stirrup diameters are always in mm. Locations and messages are always written in mm and kN/m,
with their unit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

TF = 9.80665            # kN per tf
KGF_CM2 = 0.0980665     # MPa per kgf/cm2


@dataclass(frozen=True)
class Units:
    """Factors that turn an input value into SI, and the labels used in the output."""

    name: str
    length: float       # to mm
    area: float         # to mm2
    stress: float       # to MPa
    force: float        # to kN
    moment: float       # to kN.m
    line_load: float    # to kN/m
    labels: Tuple[Tuple[str, str], ...]

    def output(self, value: Optional[float], unit: str) -> Tuple[Optional[float], str]:
        """Convert a value from SI and return it with its label."""
        factor = {"mm": self.length, "mm2": self.area, "MPa": self.stress, "kN": self.force, "kN.m": self.moment,
                  "mm2/mm": self.area / self.length}.get(unit, 1.0)
        return (None if value is None else value / factor), dict(self.labels).get(unit, unit)


SI = Units("si", 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, ())
KGF_CM = Units("kgf-cm", 10.0, 100.0, KGF_CM2, TF, TF, TF, (
    ("mm", "cm"), ("mm2", "cm2"), ("MPa", "kgf/cm2"), ("kN", "tf"), ("kN.m", "tf.m"), ("mm2/mm", "cm2/cm")))

SYSTEMS = {u.name: u for u in (SI, KGF_CM)}
