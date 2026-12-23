# Conjunctions, step 2: the panel, and a range of wind speeds

Status: designed and built while Alexis was away ("don't wait on me, do the maximum without me"). Nobody approved it yet.
Every choice below is Claude's and can be changed. Follows `2026-12-23-sciqlop-conjunctions-design.md`.

## Why

A scientist should get a catalog of conjunctions without writing code. And a constant 400 km/s wind is too crude: for Earth
and a spacecraft at 0.5 AU, going from 400 to 600 km/s moves the magnetic connection by about 10°, twice the default limit.

## Not in this step

Measured wind speed; whether instruments have data during an event; searches saved in the panel; conjunctions around a planet.

## A range of wind speeds

- `same_plasma(wind_speed=300, wind_speed_max=600)`. Without `wind_speed_max`, one speed, as before.
- An event is found when the condition holds for **at least one** speed of the range.
- Its attributes say `<condition>_closest_wind_speed` (the speed that gives the closest value, to compare with a measurement)
  and `<condition>_whole_range` (true if, at some time during the event, it holds for every speed;
  at the edges it only just holds for one).
- 41 speeds are tried, equally spaced in travel time because that is what moves the spiral evenly.
- It is generic: a condition may declare `variants(params) -> [params, ...]`. The engine evaluates each, keeps the most favourable
  at each time according to the limit, and remembers the least favourable. A plugin's condition can use it for any uncertainty.

Approaches set aside: running one search per speed and comparing catalogs (left to the user, and hard to read); a closed formula
for the spiral (exact, but only works for that condition).

## More conditions

Difference of longitude, difference of latitude, the reference's distance to the Sun, the partner's distance to the Sun.
Opposite sides of the Sun is `radial_alignment(min=175)`.

## The panel

A dock in the centre, opened from the toolbar, the View menu or the Tools menu.

```
┌ Search ────────────────────┐┌ 7 events ──────────────────────────────────────────────┐
│ Reference  [JUICE       ▾] ││ ⚠ Solar Orbiter: no orbit from 2024-03-01 to 2024-03-04 │
│            2023-04 → 2031  ││ Start            Stop       Duration  Partner  Closest  │
│ Partners   [Add…        ▾] ││ 2024-03-13 15:42 …          15.9 d    PSP      0.001°   │
│            PSP          ✕  ││ 2024-06-14 …                                            │
│            Solar Orbiter✕  ││────────────────────────────────────────────────────────│
│ Must match [any partner ▾] ││  Angle (deg)   ╲        ╱                               │
│ From [2024-01-01] to […]   ││  ───────────────╲──────╱──────── limit                  │
│ ▾ Radially aligned      ✕  ││                  ╲____╱                                 │
│   Angle at most [5] deg    ││                 2024-03-13                              │
│ [Add a condition        ▾] ││────────────────────────────────────────────────────────│
│ [Find conjunctions]        ││ Catalog [JUICE - radially aligned] [Save as catalog]    │
└────────────────────────────┘└────────────────────────────────────────────────────────┘
```

- **Condition fields are built from the condition itself**: its quantity, unit, default limit and Pydantic parameters. A condition
  added by a plugin or a notebook gets its form for free.
- **The spacecraft are typed with completion** (3DView has 241 bodies). The period each one covers is shown.
- **Find is never greyed out.** If something is missing, a message next to the button says what.
- **The name is asked when saving**, with a default, since nobody knows what to call a search before seeing its result.
- **The curve comes from the search itself**: nothing is fetched or computed again when an event is clicked.
- **An existing catalog is never replaced silently**: the panel asks, in place, "Replace its events" or "Keep it".
- States: nothing searched yet, searching (progress, cancel), found, found nothing (closest approach of each condition, so the user
  knows how far the limit is), failed (what happened, and the form is kept), 3DView unavailable (try again).
- The search runs in a thread. A late answer of a cancelled search is ignored.

## Code

- `model.py`, `engine.py`: variants; the result keeps its curves.
- `form.py`: a condition's fields from its Pydantic model. `panel.py`: the dock. `results.py`: table and curves.
  `presentation.py`: what they show, as pure functions, without Qt.
- `api.py`: unchanged for notebooks.

## Tests

Pure functions directly; widgets with a real search on made-up orbits, in an offscreen Qt; the dock in a real SciQLop window, rendered
to images and looked at.
