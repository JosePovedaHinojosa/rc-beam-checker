# Code basis

Provisions were read in **ACI CODE-318M-25** (the SI edition). Page numbers are the printed ones. Coefficients are taken from this edition and not converted, except in the misprint below. The code text is not reproduced here.

## Provisions

| Topic | Provision | Page | Where |
|---|---|---|---|
| β1, εcu and the stress block | 22.2.2, Table 22.2.2.4.3 | 438–439 | `materials.beta1`, `flexure` |
| φ for moment; εty = fy/Es | Table 21.2.2, 21.2.2.1 | 432–433 | `materials.phi_flexure` |
| φ for shear = 0.75 | Table 21.2.1(b) | 430 | `materials.PHI_SHEAR` |
| Tension-controlled beams | 9.3.3.1 | 144 | `tension_controlled` |
| Minimum flexural steel | 9.6.1.2, at every section by 18.6.3.1 | 149, 328 | `as_min` |
| Maximum ratio and two continuous bars | 18.6.3.1 | 328 | `rho_max`, `two_continuous_bars` |
| Moment strength at the faces and along the span | 18.6.3.2 | 328 | `positive_at_face`, `quarter_along_span` |
| Clear span, width and overhang | 18.6.2.1 | 327 | `clear_span`, `width`, `overhang` |
| Deep beams | 9.9.1.1(a) | 164 | `deep_beam` |
| Capacity shear; wu | 18.6.5.1, Fig. R18.6.5; 5.3.3 for the factor on L | 333 | `shear.capacity_shear`, `shear.gravity_shear` |
| Vc = 0 | 18.6.5.2 | 333 | `shear.vc_is_zero` |
| Vc | Table 22.5.5.1, 22.5.5.1.1, 22.5.5.1.3, 22.5.3 | 443–445 | `materials.vc_nominal` |
| Vs | 22.5.8.5.3 | 449 | `materials.vs_nominal` |
| Section limit | 22.5.1.2 | 442 | `section_limit` |
| Minimum stirrups | 9.6.3.1, Table 9.6.3.4 | 150–151 | `av_min` |
| Spacing for shear | Table 9.7.6.2.2 (along the length only) | 160 | `stirrup_spacing_shear` |
| Hoops within 2h, first hoop and spacing elsewhere | 18.6.4.1, 18.6.4.3 to 18.6.4.5 | 330–331 | `stirrup_spacing`, `closed_hoops`, `first_hoop` |
| High axial load | 18.6.4.6 (reported as `NO DATA`) | 331 | `axial_hoops` |
| Minimum f'c | Table 19.2.1.1 | 393 | `fc_min` |
| Maximum fy and fyt | Table 20.2.2.4(a) | 414 | `fy_max`, `fyt_max` |

## Misprints in the SI edition

1. **9.6.3.1 (p. 150):** the threshold reads φλ√f'c·bw·d, exactly as in the inch-pound edition. The 0.083 conversion factor is missing. Read literally, the SI threshold would be about six times Vc from equation (a), which makes no sense. The tool uses **0.083**·φ·λ·√f'c·bw·d.
2. **9.6.1.2 (p. 149):** the limit on fy is still written as 80,000 psi. The tool uses **550 MPa**.

18.6.3.1 (p. 328) also says "Grade 50" for the 0.02 limit. The tool applies that limit to Grade 550, as in 18.6.4.4.

## Choices where the code leaves room

- **Overhang:** 18.6.2.1(c) says 0.7·c1 in both editions, but Fig. R18.6.2 still shows 0.75·c1. The code text governs.
- **Bars stronger than Grade 420 (fy > 425 MPa):** they use the Grade 550 limits for the maximum ratio and the hoop spacing, which are stricter.
- **εty:** it is fy/Es. The 0.002 allowed for Grade 420 is not used.
- **Vc with Av ≥ Av,min:** equation (a) of Table 22.5.5.1.
- **Critical section:** shear is checked from the face of the support. The reduction to a distance d (9.4.3.2) is not used.
- **Unknown Pu:** it counts as zero in 18.6.5.2, so Vc can be zero.
- **Mpr:** all bars use the 1.25·fy yield stress, in tension and in compression.
