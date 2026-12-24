# MSA plugin: what is left

State on 2026-12-24: 0.7.0 released. Reviewed since, local and not released: records in time order, noise floors that differ,
new Fit Inspector, menu and quick-looks, error bars, and a line in the panel that moves the Inspector.
All tests pass. Looked at in SciQLop 0.15 only. The archive has the six flybys, unchanged
since April 2026, and nothing since the arrival at Mercury.

## Needs a scientist

- [ ] **The noise floor.** MSA compresses its counts on board: they can only be 13, 52, 117, 208... (13 n²). So the floors of 1, 2, 5
      and 10 counts of 0.7.0 kept the same points and gave the same fits. Two choices are left: the original one (flux 1e5, so
      117 counts and more) and every detected point. The second one keeps more records but gives a much colder core.
      A floor between them (flux 3e4, 52 counts and more, unweighted) was tried on a sample of H⁺ records:

      | Day | Records accepted, original floor | with 3e4 | Density ratio | Core temperature ratio |
      |---|---|---|---|---|
      | 2025-01-08 | 16 | 24 | 0.94 | 1.16 |
      | 2024-09-04 | 18 | 53 | 0.79 | 1.50 |
      | 2023-06-19 | 10 | 9 | 1.00 | 1.00 |

      Is it worth offering, or making the default? The χ² limit of the weighted fits would have to be set again for it.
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

- [ ] Look at it in SciQLop 0.13 and 0.14. There the dots, the fixed colours of the curves, the place of the legends and the error
      bars are missing, the right-click menu goes to the middle of the panel, and there is no line to drag.
- [ ] Export the moments with their errors and models to a file.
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
