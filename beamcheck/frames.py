"""Rules that change with the frame type. Everything else is common to all beams."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class FrameRules:
    name: str
    special_materials: bool        # limits for special moment frames (19.2.1.1, 20.2.2.4)
    fy_max: float
    fyt_max: float                 # shear
    capacity: Optional[str]        # end moments of the capacity shear: 'mpr', 'mn' or None
    vc_rule: bool                  # 18.6.5.2 can set Vc = 0 within 2h
    hoops: Optional[str]           # spacing rule within 2h: 'smf', 'imf' or None
    half_depth: Optional[str]      # provision that limits stirrups to d/2 along the span
    every_section: bool            # 18.6.3.1: minimum steel and maximum ratio at every section
    face_fraction: Optional[float]     # Mn+ / Mn- at the face
    span_fraction: Optional[float]     # Mn along the span / largest Mn at a face
    strength_article: str
    bottom_quarter: Optional[str]  # provision that asks for 1/4 of the bottom bars, continuous
    bars_article: str              # two continuous bars at both faces
    axial_article: Optional[str]   # ties required when Pu > Ag f'c / 10


RULES = {r.name: r for r in (
    FrameRules("SMF", True, 550.0, 550.0, "mpr", True, "smf", "18.6.4.5", True, 1 / 2, 1 / 4, "18.6.3.2", None,
               "18.6.3.1", "18.6.4.6"),
    FrameRules("IMF", False, 550.0, 420.0, "mn", False, "imf", "18.4.2.5", False, 1 / 3, 1 / 5, "18.4.2.2", "18.4.2.1",
               "18.4.2.1", "18.4.2.6"),
    FrameRules("OMF", False, 550.0, 420.0, None, False, None, None, False, None, None, "", "18.3.2",
               "18.3.2", None),
    # 18.14.3.3: the induced actions exceed the design strength, or were not calculated
    FrameRules("GRAVITY", True, 550.0, 420.0, "mpr", True, None, "18.14.3.2(a)", True, None, None, "", None,
               "18.6.3.1", "18.14.3.2(b)"),
    # 18.14.3.2: the induced moments and shears were checked and do not exceed the design strength
    FrameRules("GRAVITY_ELASTIC", False, 690.0, 420.0, None, False, None, "18.14.3.2(a)", True, None, None, "", None,
               "18.6.3.1", "18.14.3.2(b)"),
)}
