# sciqlop_conjunctions: design

Status: approved 2026-12-23, "at least for a start".
Scope: the whole idea, but only **step 1 (API and search engine)** is designed in full.
Step 2 (the UI) gets its own design, with mockups, once step 1 works.

## Intent

A scientist describes a configuration of spacecraft and gets a **catalog** of every interval where it holds.
Three requests started this:

- JUICE is radially aligned with another spacecraft, possibly any one of a list.
- A spacecraft sees the same plasma as another.
- A spacecraft is magnetically connected to another.

Many other conditions will follow, and nobody can list them today.

## Goals

- One search gives one SciQLop catalog.
- Adding a condition means writing one function and declaring it. Engine and UI don't change.
- Scientists never have to write code. Those who want to can do everything from a notebook.
- A search can be saved, reloaded, changed and run again.

## Non-goals for step 1

- Any UI.
- Field lines around planets (Tsyganenko, footpoints): needs a field model. Later condition.
- Measured wind speed, and thresholds on measured data. Later conditions.
- Close conjunctions around a planet (MMS, Cluster, THEMIS). See "Why the Sun first".
- Inside/outside a magnetopause or bow shock. Later condition; needs SciQLop to publish that test.
- "A and B, or C". Conditions are only combined with "and".

## Anti-goals

- A query language users must learn.
- An engine that has a special case for one condition.
- An interval that is wrong or missing without a word: gaps in the orbits must be reported.

## Constraints

- SciQLop >= 0.15, `activate(ctx)` contract. It is provisional, so pin `<0.16`.
- Orbits come from Speasy's 3DView provider: `cdpp3dview/<body>`, with `coordinate_frame` and `sampling`.
  It gives any body directly in the requested frame, so step 1 needs no rotation matrix.
- Development and regular tests use mock orbits. The live tests (`-m live`) use 3DView, and find two published encounters of
  Parker Solar Probe and Solar Orbiter.
- No network or heavy work on the GUI thread.
- Only dependencies SciQLop already has: numpy, pydantic, speasy.

## Approaches considered

| | Trade-off |
|---|---|
| **A. Library of conditions** (picked) | Each condition is a function plus a description of its parameters, from which a form can be built. A new kind of condition needs a little Python. |
| B. Query language | Compact and flexible, but users must learn it and we must maintain it. |
| C. Threshold search on any product | The most general, but users must build a product per spacecraft pair, and "same plasma" compares two different times. |

A was picked, engine first and UI second, because scientists should not have to write code.

## How it works

### Everything is a number and a limit

A condition computes one number against time for a pair of spacecraft: the *reference* and a *partner*.
The condition holds while that number is within its limit. The engine does the rest, the same way for all conditions.

### A search is data

A search is a pydantic model that converts to and from JSON. The API builds it, the UI will fill it, and saving stores it.

```json
{
  "name": "JUICE alignments",
  "reference": "JUICE",
  "partners": ["Solar Orbiter", "Parker Solar Probe", "BepiColombo"],
  "start": "2024-01-01T00:00:00Z",
  "stop": "2026-12-01T00:00:00Z",
  "match": "any",
  "conditions": [
    {"id": "sciqlop_conjunctions.radial_alignment", "limit": {"max": 5.0}, "params": {}},
    {"id": "sciqlop_conjunctions.same_plasma", "limit": {"max": 5.0}, "params": {"wind_speed": 400.0}}
  ],
  "min_duration": 0,
  "merge_gap": 0
}
```

Times are UTC. Durations are in seconds. `limit` has an optional `min` and an optional `max`, at least one of them.

- **Several conditions**: all must hold at the same time, for the same partner.
- **`match: "any"`** (default): each partner is searched on its own, and gives its own events. Events of different partners may overlap.
- **`match: "all"`**: one event while every partner matches at once. This covers "three spacecraft aligned".
- `merge_gap` joins matches separated by at most that long. Then `min_duration` drops the short ones.

An unknown condition id, an unknown parameter or a value out of bounds is refused before anything is fetched, with a message naming the field.

### A condition

```python
class WindParams(BaseModel):
    wind_speed: float = Field(400.0, gt=0, title="Solar wind speed", json_schema_extra={"unit": "km/s"})

Condition(
    id="sciqlop_conjunctions.same_plasma",
    label="Sees the same plasma",
    description="The solar wind that passed one spacecraft later reaches the other.",
    quantity="Angle",  unit="deg",
    default_limit=Limit(max=5.0),
    params=WindParams,
    evaluate=same_plasma,      # (reference, partner, times, params) -> Evaluation
)
```

- `reference` and `partner` are orbits. `orbit(times, frame)` gives an `(n, 3)` array in km.
  A condition may ask for any time, for instance later ones for a delay. The orbit fetches what it needs and remembers it.
- `times` are epoch seconds, the reference's times.
- `Evaluation` holds `value` (`(n,)`, NaN where unknown) and an optional `partner_times` (`(n,)`), for conditions
  that compare two different times.
- Conditions are plain numpy functions, with no Qt and no network, so they can be tested against exact answers.

Conditions are contributed to the extension point `sciqlop_conjunctions.conditions`. Another plugin uses
`ctx.contribute(...)`; a notebook uses `register_condition(...)`, which replaces a condition of the same id so a cell
can be run again. It has to hop to the main thread, where extension points live.

### The conditions of step 1

| Condition | The number | Parameters |
|---|---|---|
| `radial_alignment` | Angle between the two positions, seen from the Sun | none |
| `same_plasma` | The same angle, with the partner taken at `t + (r_partner - r_reference) / V` | wind speed |
| `parker_connection` | Angle between the two positions, each rotated about the solar axis by `+ Omega * r / V` | wind speed |
| `distance` | Distance between the two | none |

- The first three use the inertial frame `HCI`, whose z axis is the solar rotation axis.
- `same_plasma` solves the delay by iteration, because the partner moves during the travel. The delay is negative when
  the partner is closer to the Sun, so both directions are covered.
- `parker_connection` uses a sidereal rotation of 25.38 days. The angle includes the latitude difference.
  It is a geometric estimate: it ignores magnetic polarity and real wind structure. The description says so.
- `distance` isn't in the original list. It costs a line and shows the engine isn't tied to angles. It is in AU, uses `HCI`,
  and its default limit is 0.1 AU. Its description says it isn't meant for separations below about 1000 km.

### Why the Sun first

Step 1 targets spacecraft in the solar wind. Close conjunctions around a planet need three things it doesn't have:

- **Finer orbits** than 10 minutes. Near perigee a spacecraft moves thousands of km in that time.
- **A frame centred on the planet.** 3DView positions are float32, so in a Sun-centred frame they are rounded to 8-16 km
  at 1 AU. That is about the separation of the MMS spacecraft. The angles above are not affected.
- **Better interpolation** than linear.

None of this changes the engine or the search format: it adds a step to the search, a frame to `distance`, and finer orbits.

### The engine

1. Check the search.
2. Build the times, one every 10 minutes.
3. For each partner, evaluate each condition, and keep where all limits hold.
4. Turn that into intervals. Edges are interpolated between two samples, so they are finer than the step.
5. Apply `merge_gap`, then `min_duration`.
6. Return a `SearchResult`: the events, the search, and a list of warnings.

A search looks every 10 minutes. There is no coarse pass followed by a fine one, because it isn't needed:

- Scanning three years at that step took under 0.1 s per pair and condition on mock orbits. Fetching orbits is the real cost.
- At a Parker-like perihelion (0.046 AU), longitude moves by up to 5.7 degrees per hour, so a pass through a
  +/-5 degree window lasts well over the step.

Orbits have a point every hour, interpolated linearly. On Parker's closest pass this is at most 0.0005 degree off. A satellite of a
planet would be thousands of km off (MMS: 2500 km). An orbit that bends more than the Sun can bend it is therefore fetched again
with a point every 10 minutes (MMS: 90 km off).

Orbits come from 3DView directly. Speasy's proxy ignores the requested `sampling` and always answers every 10 minutes. It is
only asked when 3DView does not answer.

A match shorter than 10 minutes can be missed, and the documentation says so. The source of orbits checks the spacing
it receives, and warns if it is coarser than one hour.

Orbits are fetched in pieces, so a long search can report progress and be cancelled. A piece is 90 days:
1 to 2 s from 3DView, or about 15 s near a planet. Asking for several at once is not faster, the server is the limit.

### Missing data

- Outside an orbit's coverage, or in a gap, the number is NaN and never matches. Interpolation never crosses a gap; a single missing sample is not one (it costs less than 0.01°).
- Each missing stretch becomes a warning in the result, such as "BepiColombo: no orbit after 2026-12-07".
- If 3DView fails for a partner, that partner is reported as failed and the others are still searched. If the reference
  fails, or every partner does, the search raises an error.
- An event cut by the search window or by missing data is marked `truncated`.

### The catalog

Each event is the reference's interval, with these attributes:

| Attribute | Meaning |
|---|---|
| `reference`, `partners` | Which spacecraft matched |
| `<condition>_closest`, `<condition>_closest_time` | The most favourable value and when it happened |
| `partner_start`, `partner_stop` | The matching interval at the partner, for conditions with a delay |
| `<condition>_<param>` | The parameters used, such as the wind speed |
| `truncated` | True if the event is cut |
| `has_gap` | True if an orbit is missing somewhere inside the event, which `merge_gap` can cause |
| `predicted` | True if the event ends after the day of the search: it relies on a predicted orbit |
| `search` | Name of the search |

"Most favourable" is the smallest value when the limit has only a `max`, the largest when it has only a `min`, and the
value nearest the middle when it has both. With `match: "all"`, per-partner attributes carry the partner's name.

Results are saved with `SciQLop.user_api.catalogs.catalogs.save`, by default to `Catalogs (cocat-rs)//<search name>`.
Saving onto a catalog that exists is refused unless `replace=True`, because hand-made edits would be lost.
`catalogs.save` replaces events without asking, so the plugin does this check.

### The API

`activate(ctx)` returns it, so a notebook reaches it through `plugins.sciqlop_conjunctions`:

```python
c = plugins.sciqlop_conjunctions
search = c.Search(name="JUICE alignments", reference="JUICE", partners=["Solar Orbiter"],
                  start="2024-01-01", stop="2026-12-01",
                  conditions=[c.radial_alignment(max=5)])
result = c.find(search)                     # blocks; progress= and cancel= are optional
result.save()                               # -> catalog
c.values(search)                            # each number against time, as SpeasyVariables, to plot
c.conditions()                              # what is available, with parameters
c.bodies()                                  # names and coverage, from Speasy's inventory
```

`values` is what will let the UI show why an interval matched.

## Code layout

```
sciqlop_conjunctions/
  pyproject.toml
  sciqlop_conjunctions/
    __init__.py       activate(ctx)
    plugin.json
    model.py          Search, Limit, Condition, Evaluation, Event, SearchResult
    conditions.py     the four conditions
    orbits.py         3DView orbits, mock orbits
    engine.py         search -> result
    catalog.py        result -> SciQLop catalog
    api.py            what activate returns
    tests/
```

`model`, `conditions` and `engine` import neither SciQLop nor Qt. `engine` receives the source of orbits as an argument;
this is how tests use mock orbits.

## Tests

- Conditions against closed-form answers: circular orbits, where alignment times are known exactly.
- `same_plasma` gives the same pairs of intervals when reference and partner are swapped, within one step.
- Engine: interpolated edges, `any` and `all`, merging, minimum duration, gaps, truncation, a partner that fails.
- A search survives JSON and back.
- A condition contributed from outside the package works without changing the engine.
- Orbits: units, frame, NaN outside coverage, no interpolation across a gap, with Speasy's answer replaced by a fake.
- Saving to a catalog in a real SciQLop session, offscreen.
- Marked as network, run by hand before release: a search on real 3DView orbits, compared with a published alignment.

## Step 2: the UI

Its own design. Already decided:

- Everything the API can do for a search is possible without code.
- The form is built from the declared conditions, so a new condition shows up by itself.
- The user can see the number against time with its limit, and from there understand why an interval matched.
- Searches can be saved, reloaded and run again. Where they are stored is decided there.

## Left to the builder

Size of the fetched pieces, internal names, wording of messages, and how orbits are kept in memory during a search.
