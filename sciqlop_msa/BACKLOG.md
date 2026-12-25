# MSA plugin: what is left

State on 2026-12-25: 0.8.0 released and in the app store. Looked at in SciQLop 0.13, 0.14 and 0.15. The archive has the six
flybys, unchanged since April 2026, and nothing since the arrival at Mercury.

## Needs a scientist

- [ ] **The noise floor.** MSA compresses its counts on board: they can only be 13, 52, 117, 208... (13 n²). So the floors of 1, 2, 5
      and 10 counts of 0.7.0 kept the same points and gave the same fits. Two choices are left: the original one (flux 1e5, so
      117 counts and more) and every detected point. A floor between them (flux 3e4, 52 counts and more, unweighted) was tried.
      All H⁺ records of three days, redone 2026-12-25 (the first table came from samples of 10 to 18 common records and was wrong
      about the core on 2024-09-04). Ratios are medians over the records both floors accept, with the middle half in brackets:

      | Day | Floor | Fits | Original fits lost | Density ratio | Core temperature ratio |
      |---|---|---|---|---|---|
      | 2023-06-19 | original | 30 | | | |
      | 2023-06-19 | 3e4 | 30 | 3 | 0.99 (0.96-1.01) | 1.00 (0.91-1.02) |
      | 2023-06-19 | every point | 86 | 22 | 1.04 (1.03-1.07) | 1.00 (0.96-1.02) |
      | 2024-09-04 | original | 184 | | | |
      | 2024-09-04 | 3e4 | 446 | 1 | 0.83 (0.63-1.01) | 1.03 (0.64-2.90) |
      | 2024-09-04 | every point | 757 | 25 | 0.99 (0.70-1.17) | 0.12 (0.06-0.52) |
      | 2025-01-08 | original | 52 | | | |
      | 2025-01-08 | 3e4 | 75 | 2 | 0.95 (0.87-1.00) | 1.07 (1.00-1.93) |
      | 2025-01-08 | every point | 116 | 38 | 0.88 (0.52-1.00) | 1.16 (1.00-2.99) |

      Every point loses the brightest spectra: 84 of the 85 lost fits are above the χ² limit of 50, because their counting errors are
      tiny. That limit has to change before this floor is used, and the method page should say so.
      Is 3e4 worth offering, or making the default?
- [ ] **The effective temperature with a kappa halo.** It is often not fixed by the data: κ stops at its lower limit (1.55), where the
      energy is in a tail beyond the last point. Number of H⁺ fits, and how many leave each moment free by more than a factor 3:

      | Day | Noise floor | Fits | Density | T core | T effective |
      |---|---|---|---|---|---|
      | 2025-01-08 | original | 52 | 6 | 11 | 12 |
      | 2025-01-08 | every point | 116 | 4 | 5 | 65 |
      | 2024-09-04 | original | 184 | 54 | 75 | 120 |
      | 2024-09-04 | every point | 757 | 3 | 12 | 348 |

      Should such a fit be rejected, or κ be kept further from 1.5?
- [ ] **Alphas and heavies.** Heavies use the mass of O+, and the total the mass of the proton: good enough for what they are used for?

## Can be done now

- [ ] In SciQLop 0.13 and 0.14 the dots and the error bars are missing, there is no line to drag, and the legends of the Fit Inspector
      cover some points on the right. The right-click menu goes to the middle of the panel in 0.14, and does not exist in 0.13.
- [ ] The error bars are too short for the density when every detected point is used: the weakest points pull it up by 5 to 10 %.

## To fix elsewhere

- [ ] SciQLop: `user_api` has no error bars. `quicklooks.py` goes through `graph._impl`.
- [ ] SciQLop: a colour map starts in log scale, so `graph.z_log_scale = True` changes nothing and is not seen as the user's choice.
      The `SCALETYP` of the file then makes it linear when the data arrives (`core/plot_hints.py`, `_set_unless_user_changed`).
      `quicklooks.py` sets the style at the first data to get around it.
- [ ] SciQLopPlots: `rescale_axes()` does nothing on a plot whose first curve holds only NaN.
      The Fit Inspector sets its ranges itself.
- [ ] SciQLopPlots: a scatter keeps its previous colour on screen when `set_theme` then `set_colors` run in the same event.
      The Fit Inspector asks for one more redraw.

## Waits for the archive

- [ ] New data from Mercury orbit: `flybys.yaml` lists only flybys, and there will be months of data instead of days.
      The day list of the Fit Inspector and the flyby menu come from it too.
- [ ] Keep or drop spectra by their quality flags: `quality_level` and `quality_bitmask` hold only fill values in every file so far.
