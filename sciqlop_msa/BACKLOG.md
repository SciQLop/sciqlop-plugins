# MSA plugin: what is left

State on 2026-12-27: 0.9.1 released and in the app store. The archive has the six flybys, unchanged since April 2026, and nothing
since the arrival at Mercury.

Not released yet: the Fit Inspector shows the points and the model in one plot, and their ratio below.

## Needs a scientist

- [ ] **Which noise floor by default?** 30 counts today, as the instrument team asked before knowing this: a floor invents a cold core in a faint
      plasma. H⁺, every record, 2026-12-27 (T hot "free" = not fixed by the data within a factor 3):

      | Day | Noise floor | Fits | Original fits lost | T hot free | Fits with a T hot |
      |---|---|---|---|---|---|
      | 2023-06-19 | original | 26 | | 11 | 26 |
      | 2023-06-19 | 30 counts | 28 | 3 | 10 | 28 |
      | 2023-06-19 | background | 416 | 0 | 0 | 52 |
      | 2024-09-04 | original | 184 | | 116 | 184 |
      | 2024-09-04 | 30 counts | 445 | 1 | 301 | 445 |
      | 2024-09-04 | background | 652 | 0 | 0 | 561 |
      | 2025-01-08 | original | 52 | | 25 | 52 |
      | 2025-01-08 | 30 counts | 71 | 3 | 35 | 71 |
      | 2025-01-08 | background | 217 | 0 | 1 | 87 |

      Proposal: the fitted background by default.
- [ ] **The 11 eV signal of 2023-06-19.** H⁺ peaks at 11 eV during the whole day (0.7 ion per record at the peak), fitted as 0.1 cm⁻³
      at 4 eV in 373 records of 580. Not a background. Ions of the spacecraft?
- [ ] **Alphas and heavies.** Heavies use the mass of O+, and the total the mass of the proton: good enough for what they are used for?

## Can be done now

- [ ] In SciQLop 0.13 and 0.14 the dots and the error bars are missing, there is no line to drag, and the legends of the Fit Inspector
      cover some points on the right. In 0.13 the points used by the fit are drawn hollow, like the others. The right-click menu goes to the middle of the panel in 0.14, and does not exist in 0.13.

## To fix elsewhere

- [ ] SciQLopPlots: `VPlotsAlign` measures the tick labels 16 ms after a scale changes, sometimes before they are drawn, and leaves the
      plots of a panel misaligned. The Fit Inspector asks for a second alignment.
- [ ] SciQLop: `user_api` has no error bars. `quicklooks.py` goes through `graph._impl`.
- [ ] SciQLop: a colour map starts in log scale, so `graph.z_log_scale = True` changes nothing and is not seen as the user's choice.
      The `SCALETYP` of the file then makes it linear when the data arrives (`core/plot_hints.py`, `_set_unless_user_changed`).
      `quicklooks.py` sets the style at the first data to get around it.
- [ ] SciQLopPlots: `rescale_axes()` does nothing on a plot whose first curve holds only NaN.
      The Fit Inspector sets its ranges itself.
- [ ] SciQLopPlots: a scatter keeps its previous colour on screen when `set_theme` then `set_colors` run in the same event.
      The Fit Inspector asks for one more redraw.

## Waits for the archive

- [ ] **3D distributions.** `ion_fit.fit_ions` takes an array of any shape: `test_ion_fit.py` fits a flowing plasma in 64 energies and
      12 directions, a third of the sky. Missing: the look directions and the number of ions of the real files.
- [ ] New data from Mercury orbit: `flybys.yaml` lists only flybys, and there will be months of data instead of days.
      The day list of the Fit Inspector and the flyby menu come from it too.
- [ ] Keep or drop spectra by their quality flags: `quality_level` and `quality_bitmask` hold only fill values in every file so far.
