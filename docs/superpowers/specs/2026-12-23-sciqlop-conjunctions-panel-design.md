# Conjunctions, step 2: the panel, and a range of wind speeds

Status: designed and built while Alexis was away ("don't wait on me, do the maximum without me"). Nobody approved it yet.
Every choice below is Claude's and can be changed. Follows `2026-12-23-sciqlop-conjunctions-design.md`.

## Why

A scientist should get a catalog of conjunctions without writing code. And a constant 400 km/s wind is too crude: for Earth
and a spacecraft at 0.5 AU, going from 400 to 600 km/s moves the magnetic connection by about 10°, twice the default limit.

## Not in this step

Whether instruments other than the plasma ones have data during an event; conjunctions around a planet.

## A range of wind speeds

- `same_plasma(wind_speed=300, wind_speed_max=600)`. Without `wind_speed_max`, one speed, as before.
- An event is found when the condition holds for **at least one** speed of the range.
- Its attributes say which speed it needs as it starts and as it stops (`<condition>_start_wind_speed`, `_stop_wind_speed`), to
  compare with a measurement, and `<condition>_whole_range`: true if, at some time during the event, any speed would do.
- The speeds tried are equally spaced in travel time because that is what moves the spiral evenly. The engine starts with 9, and
  tries more (at most 400) when the number changes too much from one to the next for the limit. Beyond, a warning says so.
- A speed whose result is unknown makes the time unknown, unless another speed is inside the limit.
- It is generic: a condition may declare `variants(params, count) -> [params, ...]`. The engine evaluates each, keeps the most favourable
  at each time according to the limit, and remembers the least favourable. A plugin's condition can use it for any uncertainty.

Approaches set aside: running one search per speed and comparing catalogs (left to the user, and hard to read); a closed formula
for the spiral (exact, but only works for that condition).

## The measured wind

- A box in the panel, off by default, or `with_measured_wind(result)` in a notebook. It does not change which events are found.
- Each event gets the median speed measured at each spacecraft, and which fraction of the event was measured, so it also says
  whether there is plasma data. At the partner, it looks at the time the plasma or the field line is there.
- The conditions that depend on the wind are computed again with these speeds: `<condition>_with_measured_wind` and
  `<condition>_measured_wind_agrees`. Each spacecraft has its own spiral; the plasma travels at the mean of both speeds. When only
  one is measured, it is used for both.
- Decided for the user: the range finds candidates (one speed is enough), and the measurement confirms them. Requiring every speed
  would miss real conjunctions; searching with the measurement only would miss all the times without data.
- NASA's hourly merged data on CDAWeb, for 12 bodies (`measurements.py`). Others, JUICE for one, are named in a warning.

## Around the search

- The last 15 searches are kept in SciQLop's data folder and the last one is back in the form at start.
- An event can be shown in any plot panel, at the time of the reference or of the partner. The panel's zoom limit is raised when
  the event is longer, or only its middle would be shown.
- One click gives the period when the orbits are known, and one adds the spacecraft that measured the solar wind in the period.
- All events are marked on the curves (up to 200), the selected one is stronger.

## The window never freezes

Searches, downloads and saves run in a thread. Pauses in a real SciQLop window, once started: 6 ms during a search of one year,
6 ms for nine years, about 50 ms to show the results. A separate process was considered: it would gain nothing measurable, and
conditions defined in a notebook could not be sent to it. Cancel also stops the calculation, not only the downloads.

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
- **A map shows the event from above the Sun**, with the Earth at the bottom. Each spacecraft is drawn at the closest approach, when it sees the event, in a
  frame that does not turn, so spacecraft that see the same plasma are really in line. The distances to the Sun are in the table and
  in the catalog.
- **"Radially aligned" starts at 10 degrees, not 5**: with 5, 36 of the 168 past alignments listed by Telloni (2023) are missed,
  because latitudes differ. An event too many is easier to discard than a missing one is to notice.
- **Every event is ticked at first, and only ticked events are saved or copied.** Unticking removes nothing, so it can be undone.
- **"Plot the data" opens a panel with the wind at each spacecraft**: field, speed and density, one row per spacecraft and quantity.
  A partner that sees the plasma later is shifted to the time of the reference. The event is shaded. Events over 30 days use hourly
  data. The products of each spacecraft are a table in `quicklook.py`: the finest first, the coarsest last.
- **"Only during" limits a search to a catalog**, such as a list of CMEs: a conjunction is kept, whole, when it overlaps an event at
  the time the reference sees it.
- **The first visit offers examples**, which fill the form and search: one click shows what the plugin does.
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

## Added on 2026-12-24

- **Timeline.** Above the table, a row per partner that has an event, along the whole period. A click selects the event.
  Hidden for a single event, and can be turned off.
- **Separation.** The sentence about an event gives how far ahead or behind in longitude, and north or south in latitude,
  each partner is from the reference, in the inertial solar frame and at the time each one sees the event.
- **Plot the data** goes back to the panel of an event already plotted, unless it was closed.
- **Form.** The list of partners grows with its content, and "any or all partners" is only asked with several of them.
- **Open a catalog.** Every saved event carries the search that found it, so a catalog can be opened again, here or by a
  colleague: events as they are now, form, curves and map. Events from elsewhere are not shown, and the panel says that
  replacing the catalog would remove them. It is saved back in place, unless it is renamed. `api.load(path)` in a notebook.
- **Warnings** in the table carry a sign: the theme overrides the color of a selected row.
- **Tick only** the events of one partner, or those that hold with the measured wind.
- **Catalogs of others** are not trusted: their text is never shown as HTML nor copied as a spreadsheet formula, and a
  period is at most 200 years long.
- **Legends** of the plotted data are unfolded, so each component has its name and color. This needs a SciQLopPlots with
  `set_legend_expanded`; with an older one the legend stays folded, and a click unfolds it.
- **Foot of the field lines.** The sentence about an event gives the Carrington longitude, latitude and rotation where each field
  line leaves the Sun, and the wind speed this assumes. It is saved with the event (`footpoints.py`). For the same plasma, the speed
  is the one that takes it from the reference to the partner: with another one, a single parcel would have two origins.
- **Plot the data draws values, no longer products of SciQLop.** The one-minute files of Stereo-A and B have fill values that they do not
  declare (-1e30), and the axis went down to it. The rows also show the length of vectors, |B| and |V|. In exchange, such a panel cannot be
  kept as a SciQLop template.
- **Curves.** The title gives the limit and says it is the red line, no curve is close to red, and names are side by side.
- **The events first, the measured wind after.** Events come from orbits in seconds; CDAWeb can take minutes when it is silent. The
  table is completed when the wind is known, and keeps the ticks, the selection, the order and the name. *Skip* keeps the events,
  *Look up the wind* starts it again. When both sources of a spacecraft fail, nothing is written about it, rather than "0 % measured".
- **Empty plots** say "No data at this time", or in a banner that CDAWeb does not answer.
