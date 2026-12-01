# Changelog

## 0.2.0 — 2026-12-01

Detailing and frame types (phase 2).

- New frame types: IMF, OMF and beams outside the seismic system (`GRAVITY` and `GRAVITY_ELASTIC`). SMF rules no longer apply to the others.
- Strength provided counts only the developed part of each bar, and the check against Mu applies 9.7.3.3. Mpr and the strengths that set a requirement still count every bar in full.
- New checks: lap splices, anchorage at the supports, joint depth, clear spacing, layers, crack control, skin steel, spacing of stirrup legs, seismic hooks outside 2h and bars longer than the stock length.
- 25.4.3.1 of the SI edition prints 21 instead of 4.2 for hooks, which is not conservative. The tool uses 4.2.
- New optional columns and `splices.csv`. Files for 0.1.0 still work, but spans that were OK are now INCOMPLETE until the new data is added.
- The stirrup limits that depend on shear are now `NO DATA`, instead of missing, when the shear is unknown.
- Faster: the neutral axis search stops when it converges.

## 0.1.0 — 2026-11-30

First version: the core for special moment frames (phase 1).

- Span model with bar groups and stirrup zones. A missing value is never treated as zero or OK.
- Mn, φMn and Mpr by strain compatibility, with compression steel, a T flange and optional slab steel.
- Capacity design shear in both sway directions, checked in every stirrup zone, with Vc = 0 per 18.6.5.2 and the spacing that would work.
- Geometry, material, longitudinal and stirrup checks for SMF beams.
- Optional checks against factored actions from analysis.
- CSV input and output in SI or kgf-cm, and a command line.
