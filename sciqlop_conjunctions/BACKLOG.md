# Conjunctions plugin: what is left

State on 2026-12-24: complete and usable, on local `main`, never pushed nor published. 593 local tests pass.
Design: `docs/superpowers/specs/2026-12-23-sciqlop-conjunctions-*.md`. Guide: "Conjunctions" in the root `README.md`.

## Before a release

- [ ] Rerun the live tests that need CDAWeb (`CONJUNCTIONS_LIVE=1 pytest -m live`): NASA's server was unreachable at the end of
      the last session. These three could not run since: `test_the_wind_at_parker_is_measured_during_a_published_encounter`,
      `test_every_product_exists`, `test_real_products_have_the_components_expected_and_no_fill_value`.
- [ ] Review of the latest commits by Mistral (`vibe` needs its user to sign in).
- [ ] Have one or two colleagues try it, before any new feature.
- [ ] Push, tag, publish: only when asked. It needs SciQLop 0.15; an install whose metadata says 0.14.2 skips the plugin.

## Improvements, in this order

- [ ] **When nothing is found**, a button that widens the limit to the closest approach and searches again. The panel already says
      "closest: 5.4 deg, the limit is at most 5 deg".
- [ ] **How sure a magnetic connection is**: a range for the foot of the field lines, from the uncertainty of the wind speed,
      instead of one longitude.

## Elsewhere

- [ ] SciQLopPlots 0.54.0 unfolds a legend from code (merged, PR #156). Waits for SciQLop to require it: still 0.53.1 on 2026-12-24.
      Until it is released, the legends of vectors stay folded. The plugin uses it as soon as it is there.
- [ ] Fill values of Stereo-A and B in every SciQLop plot: see `../cdaweb-master-audit/README.md`. This plugin cleans its own.
- [ ] Speasy drops CDAWeb when NASA is down as it starts, though the cache server of the lab could still give the data.
