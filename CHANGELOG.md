# Changelog

## 0.3.0 — 2026-12-02

Web app, ETABS forces and PDF reports (phase 3).

- `app.py` (Streamlit): span table with filters, checks and figures of the selected span, and downloads. The checks are cached, so hundreds of spans stay responsive.
- Figures of each span: elevation, shear along the span (Ve against φVn per stirrup zone) and flexural strength along the span with the developed steel.
- PDF reports: a summary of every span and the detailed report of selected spans.
- Import of the ETABS table "Element Forces - Beams" (CSV, pasted or XLSX) through a map of spans: envelope of the design combinations, Vu with E doubled and Vg at the faces from a gravity combination. Units are read from the export.
- Command line: `--etabs`, `--etabs-map`, `--gravity-combo`, `--e2-combos`, `--pdf` and `--pdf-spans`.
- `write_spans` writes a spans file, for example with the Vg taken from ETABS.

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
