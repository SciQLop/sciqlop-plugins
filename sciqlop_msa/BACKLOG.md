# MSA plugin: what is left

State on 2026-12-24: 0.7.0 released. Reviewed since, local and not released: records in time order, noise floors that differ,
new Fit Inspector, menu and quick-looks. All tests pass. Looked at in SciQLop 0.15 only. The archive has the six flybys, unchanged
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
- [ ] **Alphas and heavies.** Heavies use the mass of O+, and the total the mass of the proton: good enough for what they are used for?

## Can be done now

- [ ] Look at it in SciQLop 0.13 and 0.14. There the dots, the fixed colours of the curves and the place of the legends are missing.
- [ ] Clicking a time in the moments plot moves the Fit Inspector to that spectrum. It needs a hook on the cursor of a panel in SciQLop.
      Until then, the right-click menu of a panel goes to its middle.

## To fix elsewhere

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
