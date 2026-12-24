# MSA plugin: what is left

State on 2026-12-24: 0.7.0 released and pushed, 113 tests pass. The archive has the six flybys, unchanged since April 2026,
and nothing since the arrival at Mercury.

## Needs a scientist

- [ ] **The noise floor.** The default drops flux under 1e5, about 100 counts, and is the main cause of gaps in the moments. A floor
      in counts keeps more records, but gives a much colder core on the same records (about 0.12 times). Which one should be the default?
- [ ] **Alphas and heavies.** Heavies use the mass of O+, and the total the mass of the proton: good enough for what they are used for?

## Can be done now

- [ ] The root `README.md` says almost nothing of the plugin: neither the moments, the Fit Inspector, the flybys nor the login.
- [ ] Clicking a time in the moments plot moves the Fit Inspector to that spectrum. It needs a hook on the cursor of a panel in SciQLop:
      check whether 0.15 has one.

## Waits for the archive

- [ ] New data from Mercury orbit: `flybys.yaml` lists only flybys, and there will be months of data instead of days.
- [ ] Keep or drop spectra by their quality flags: `quality_level` and `quality_bitmask` hold only fill values in every file so far.
