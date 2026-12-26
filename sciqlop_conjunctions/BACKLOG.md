# Conjunctions plugin: what is left

State on 2026-12-26: 0.1.2 released and in the app store, for SciQLop 0.15 (0.15.0.dev0 included). Not released yet: the same CME at
several spacecraft (`cme.py`, design in `docs/superpowers/specs/2026-12-25-sciqlop-conjunctions-same-cme-design.md`), a lighter panel, and
wind from the same source on the Sun (`same_source.py`, and `wind_checks.py` for the measured wind), and
a fix: a spacecraft whose orbit is missing for a part of the period (Europa Clipper after 2030) was left out of the whole search.
Design: `docs/superpowers/specs/2026-12-23-sciqlop-conjunctions-*.md`. Guide: "Conjunctions" in the root `README.md`.

## Still to check

- [ ] Rerun the live tests that need CDAWeb (`CONJUNCTIONS_LIVE=1 pytest -m live`): NASA's server did not answer on 2026-12-24
      and 2026-12-25. These three could not run on the released code:
      `test_the_wind_at_parker_is_measured_during_a_published_encounter`, `test_every_product_exists`,
      `test_real_products_have_the_components_expected_and_no_fill_value`.
- [ ] *Find the same CMEs* with the real public catalogs of CoCat, signed in: only tried with the same files read from HELIO4CAST.
- [ ] Have one or two colleagues try it, before any new feature.

## Improvements, in this order

- [ ] **When nothing is found**, a button that widens the limit to the closest approach and searches again. The panel already says
      "closest: 5.4 deg, the limit is at most 5 deg".
- [ ] **How sure a magnetic connection is**: a range for the foot of the field lines, from the uncertainty of the wind speed,
      instead of one longitude.

- [ ] **Surer links between CMEs**: about half of those made by arrival time are coincidences. Comparing the magnetic field at both
      spacecraft, or the launch time from DONKI or HIGeoCAT, could tell them apart.
- [ ] **Wind from the same source**: ask the authors of Dakeyo et al. 2026 for their 548 slots, to compare them one by one. Results so
      far in `docs/superpowers/specs/2026-12-25-sciqlop-conjunctions-same-source-design.md`.
- [ ] **SPAN-i when a few hours only are measured**: the speed of an event comes from the hourly data as soon as one hour is known
      (1 % of 2021-08-10 to 15), SPAN-i is only used when there is none. The hours of *Winds alike* do use both.

## Set aside on 2026-12-26, with Vincent, not to spread too thin

- A model of the corona (PFSS): https://connect-tool.irap.omp.eu/ does it.
- Magnetic connections in the magnetosphere (Tsyganenko 96): the CST of 3DView does it.

## Elsewhere

- [ ] Fill values of Stereo-A and B in every SciQLop plot: see `../cdaweb-master-audit/README.md`. This plugin cleans its own.
- [ ] Speasy drops CDAWeb when NASA is down as it starts, though the cache server of the lab could still give the data.
