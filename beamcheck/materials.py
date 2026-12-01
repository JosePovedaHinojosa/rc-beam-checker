"""Code coefficients in SI units (N, mm, MPa).

Every value is taken from ACI CODE-318M-25 (the SI edition), never converted from the
inch-pound edition. Each one names its provision. See docs/code_basis.md for the misprints of
the SI edition and the values used instead.
"""
from __future__ import annotations

import math

ES = 200_000.0        # 20.2.2.2
EPS_CU = 0.003        # 22.2.2.1
PHI_SHEAR = 0.75      # Table 21.2.1(b)
MPR_FACTOR = 1.25     # definition of Mpr: tensile stress of at least 1.25 fy

FC_MIN_SMF = 21.0     # Table 19.2.1.1, special moment frames
FC_MIN = 17.0         # Table 19.2.1.1, general
FY_MAX_AS_MIN = 550.0  # 9.6.1.2 (80,000 psi)
SQRT_FC_MAX = 8.3     # 22.5.3.1, MPa

# Highest fy treated as Grade 420 in 18.6.3.1 and 18.6.4.4. The code gives limits for Grades 420
# and 550 only. Anything stronger than Grade 420 uses the Grade 550 limits, which are stricter.
FY_GRADE_420 = 425.0


def beta1(fc: float) -> float:
    """Table 22.2.2.4.3."""
    if fc <= 28.0:
        return 0.85
    if fc >= 55.0:
        return 0.65
    return 0.85 - 0.05 * (fc - 28.0) / 7.0


def yield_strain(fy: float) -> float:
    """21.2.2.1. fy/Es, without the 0.002 permitted for Grade 420."""
    return fy / ES


def phi_flexure(eps_t: float, fy: float) -> float:
    """Table 21.2.2, transverse reinforcement other than spirals."""
    eps_ty = yield_strain(fy)
    if eps_t <= eps_ty:
        return 0.65
    if eps_t >= eps_ty + 0.003:
        return 0.90
    return 0.65 + 0.25 * (eps_t - eps_ty) / 0.003


def is_grade_420(fy: float) -> bool:
    return fy <= FY_GRADE_420


def rho_max_smf(fy: float) -> float:
    """18.6.3.1."""
    return 0.025 if is_grade_420(fy) else 0.020


def hoop_bar_multiple(fy: float) -> int:
    """18.6.4.4(c) and (d): 6 db for Grade 420, 5 db for Grade 550."""
    return 6 if is_grade_420(fy) else 5


def as_min(fc: float, fy: float, bw: float, d: float) -> float:
    """9.6.1.2, mm2."""
    fy = min(fy, FY_MAX_AS_MIN)
    return max(0.25 * math.sqrt(fc) / fy, 1.4 / fy) * bw * d


def av_min_per_s(fc: float, fyt: float, bw: float) -> float:
    """Table 9.6.3.4(a) and (b), mm2/mm."""
    return max(0.062 * math.sqrt(fc) * bw / fyt, 0.35 * bw / fyt)


def size_effect(d: float) -> float:
    """Eq. (22.5.5.1.3)."""
    return min(1.0, math.sqrt(2.0 / (1.0 + d / 250.0)))


def vc_nominal(fc: float, lam: float, bw: float, d: float, rho_w: float, has_av_min: bool) -> float:
    """Vc without axial force, N. Table 22.5.5.1 with the limits of 22.5.5.1.1 and 22.5.3.1.

    With Av >= Av,min the code allows equation (a) or (b); this uses (a). With Av < Av,min it uses (c).
    """
    root = math.sqrt(fc)
    if has_av_min:                                     # 22.5.3.2 lifts the 8.3 MPa limit
        stress = 0.17 * lam * root
    else:
        root = min(root, SQRT_FC_MAX)
        stress = 0.66 * size_effect(d) * lam * rho_w ** (1.0 / 3.0) * root
    stress = min(max(stress, 0.083 * lam * root), 0.42 * lam * root)
    return stress * bw * d


def vs_nominal(av: float, fyt: float, d: float, s: float, fyt_max: float) -> float:
    """Eq. (22.5.8.5.3), N. fyt_max comes from the frame type (Table 20.2.2.4(a))."""
    return av * min(fyt, fyt_max) * d / s


def section_shear_limit(fc: float, vc: float, bw: float, d: float) -> float:
    """Eq. (22.5.1.2) without phi, N."""
    return vc + 0.66 * math.sqrt(fc) * bw * d


def av_min_threshold(fc: float, lam: float, bw: float, d: float) -> float:
    """9.6.3.1 without phi, N. The SI edition omits the 0.083 factor; see docs/code_basis.md."""
    return 0.083 * lam * math.sqrt(fc) * bw * d


def s_max_legs(vs_required: float, fc: float, bw: float, d: float) -> float:
    """Table 9.7.6.2.2, spacing of legs across the width, mm."""
    if vs_required <= 0.33 * math.sqrt(fc) * bw * d:
        return min(d, 600.0)
    return min(d / 2.0, 300.0)


def s_max_crack(fy: float, cc: float) -> float:
    """Table 24.3.2 with fs = 2/3 fy (24.3.2.1), mm."""
    fs = 2.0 * fy / 3.0
    return min(380.0 * 280.0 / fs - 2.5 * cc, 300.0 * 280.0 / fs)


def s_max_shear(vs_required: float, fc: float, bw: float, d: float) -> float:
    """Table 9.7.6.2.2, spacing along the length, mm."""
    if vs_required <= 0.33 * math.sqrt(fc) * bw * d:
        return min(d / 2.0, 600.0)
    return min(d / 4.0, 300.0)
