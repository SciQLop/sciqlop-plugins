# Conjunctions plugin: what is left

State on 2026-12-25: 0.1.2 released and in the app store, for SciQLop 0.15 (0.15.0.dev0 included).
Design: `docs/superpowers/specs/2026-12-23-sciqlop-conjunctions-*.md`. Guide: "Conjunctions" in the root `README.md`.

## Still to check

- [ ] Rerun the live tests that need CDAWeb (`CONJUNCTIONS_LIVE=1 pytest -m live`): NASA's server did not answer on 2026-12-24
      and 2026-12-25. These three could not run on the released code:
      `test_the_wind_at_parker_is_measured_during_a_published_encounter`, `test_every_product_exists`,
      `test_real_products_have_the_components_expected_and_no_fill_value`.
- [ ] Have one or two colleagues try it, before any new feature.

## Improvements, in this order

- [ ] **When nothing is found**, a button that widens the limit to the closest approach and searches again. The panel already says
      "closest: 5.4 deg, the limit is at most 5 deg".
- [ ] **How sure a magnetic connection is**: a range for the foot of the field lines, from the uncertainty of the wind speed,
      instead of one longitude.

## Elsewhere

- [ ] Fill values of Stereo-A and B in every SciQLop plot: see `../cdaweb-master-audit/README.md`. This plugin cleans its own.
- [ ] Speasy drops CDAWeb when NASA is down as it starts, though the cache server of the lab could still give the data.
