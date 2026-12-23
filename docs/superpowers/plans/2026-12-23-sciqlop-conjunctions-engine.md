# sciqlop_conjunctions, step 1: search engine and API. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A SciQLop plugin whose Python API finds the intervals when spacecraft are in a chosen configuration and saves them as a catalog.

**Architecture:** A search is a pydantic model. A condition is a pure numpy function giving one number against time, plus a limit. The engine turns numbers into intervals with a small interval algebra, and gets orbits through an injected callable, so it knows neither Speasy nor SciQLop. The SciQLop side (extension point, catalog, `activate`) is a thin layer on top.

**Tech Stack:** Python >= 3.10, numpy, pydantic 2, speasy, SciQLop 0.15 plugin contract, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-sciqlop-conjunctions-design.md`

## Global Constraints

- Dependencies: `numpy`, `pydantic>=2`, `speasy>=1.11.0`, `SciQLop>=0.15.0.dev0,<0.16.0`. The same list goes in `pyproject.toml` and `plugin.json`. No other dependency.
- `model.py`, `intervals.py`, `conditions.py`, `orbits.py` and `engine.py` import neither SciQLop nor Qt at module level. Only `orbits.py` may import speasy, and only inside functions.
- Internal times are epoch seconds UTC (`float`). Positions are `(n, 3)` float64 km. Angles are degrees.
- The step is 600 s, a module constant `STEP`. It is not a search setting.
- Condition ids start with `sciqlop_conjunctions.`. The extension point is `sciqlop_conjunctions.conditions`.
- Nothing fails silently: a missing orbit gives a warning, and a bad search raises before any fetch.
- Code style: small pure functions, no comment-decorated blocks, `simplify:` comment on a deliberate shortcut.
- Tests never use the network, except those marked `live`, which are off by default.
- Run tests with the SciQLop dev environment, never `uv run` or `pip install`. From the repo root:
  `PYTHONPATH=$PWD/sciqlop_conjunctions QT_QPA_PLATFORM=offscreen ../SciQLop/.venv/bin/python -m pytest sciqlop_conjunctions -v`
  Below, **RUN** means this command, and **RUN x** means the same with `sciqlop_conjunctions/sciqlop_conjunctions/tests/x` as the target.
- One test run at a time, in the foreground.
- Commit on `main` with explicit paths, never `git add -A`: `docs/sciqlop-user-api-retro-2026-05-16.md` and `sciqlop_radio/uv.lock` are not ours. Never push. End commit messages with the attribution line in force for the session.

## Review Focus

1. A misspelt or miscased spacecraft ("Juice", "SolarOrbiter"): an error that suggests the right name, before any fetch. (Task 4)
2. A window with no orbit at all, such as JUICE in 2020: no events and a warning, not a crash or a silent empty result. (Task 5)
3. Dates typed without a time zone, or with one that isn't UTC: read as UTC, or converted to it. (Task 1)
4. A contributed condition that raises or returns the wrong shape: an error naming that condition. (Task 5)
5. Saving a search that found nothing: refused with a clear message, instead of leaving an empty catalog. (Task 6)

## Files

All under `sciqlop_conjunctions/sciqlop_conjunctions/`, except the first.

| File | Responsibility |
|---|---|
| `../pyproject.toml`, `plugin.json` | Packaging |
| `model.py` | Search, limits, conditions, events, results, errors |
| `intervals.py` | Interval algebra on numbers against time |
| `conditions.py` | The four conditions |
| `orbits.py` | 3DView orbits, circular mock orbits |
| `engine.py` | Search to result |
| `catalog.py` | Result to SciQLop catalog |
| `api.py` | What `activate` returns |
| `__init__.py` | `activate(ctx)` |
| `tests/` | One test file per module, plus `conftest.py` |

---

### Task 1: Package and model

**Files:**
- Create: `sciqlop_conjunctions/pyproject.toml`, `plugin.json`, empty `__init__.py`, `model.py`, `tests/__init__.py`, `tests/conftest.py`
- Test: `tests/test_model.py`

**Interfaces (Produces, in `model.py`):**

```python
class ConjunctionError(Exception): ...
class InvalidSearch(ConjunctionError, ValueError): ...
class OrbitError(ConjunctionError):  # .body: str
    def __init__(self, body: str, reason: str)
class Cancelled(ConjunctionError): ...

class Limit(BaseModel):              # frozen
    min: float | None = None
    max: float | None = None
    def margin(self, values: np.ndarray) -> np.ndarray   # >= 0 inside, < 0 outside, NaN where values are NaN
    def best(self, values: np.ndarray) -> int            # index of the most favourable non-NaN value

class ConditionUse(BaseModel):       # frozen
    id: str
    limit: Limit | None = None       # None: the condition's default
    params: dict[str, Any] = {}

class Search(BaseModel):             # frozen, extra="forbid"
    name: str
    reference: str
    partners: tuple[str, ...]
    start: datetime
    stop: datetime
    match: Literal["any", "all"] = "any"
    conditions: tuple[ConditionUse, ...]
    merge_gap: float = 0.0           # seconds, >= 0
    min_duration: float = 0.0        # seconds, >= 0

class NoParams(BaseModel): ...       # extra="forbid"

OrbitLike = Callable[[np.ndarray, str], np.ndarray]   # (times, frame) -> (n, 3) km, NaN where unknown

@dataclass(frozen=True)
class Evaluation:
    value: np.ndarray
    partner_times: np.ndarray | None = None

@dataclass(frozen=True)
class Condition:
    id: str; label: str; description: str; quantity: str; unit: str
    default_limit: Limit
    evaluate: Callable[[OrbitLike, OrbitLike, np.ndarray, BaseModel], Evaluation]
    params: type[BaseModel] = NoParams
    @property
    def short_name(self) -> str      # part of the id after the last "."

@dataclass(frozen=True)
class Event:
    start: datetime; stop: datetime; partners: tuple[str, ...]; attributes: dict[str, Any]

@dataclass(frozen=True)
class SearchResult:
    search: Search; events: tuple[Event, ...]; warnings: tuple[str, ...]; failed: tuple[str, ...]
```

- [ ] **Step 1: Packaging files.** Copy the shape of `sciqlop_pyspedas/pyproject.toml` and its `plugin.json`: name `sciqlop-conjunctions`, version `0.1.0`, description "Find when spacecraft are aligned, see the same plasma or are magnetically connected, and save it as a catalog", dependencies from Global Constraints, `test = ["pytest", "pytest-qt"]`, the `live` marker with `addopts = "-m 'not live'"`. In `plugin.json`, `"name": "Conjunctions"` and `"dependencies": []`.
- [ ] **Step 2: `tests/conftest.py`.** Before any import of speasy or SciQLop, point `SPEASY_CACHE_PATH`, `XDG_CONFIG_HOME` and `XDG_DATA_HOME` at fresh temporary directories, and set `SPEASY_SKIP_INIT_PROVIDERS=1` unless `CONJUNCTIONS_LIVE=1`.
- [ ] **Step 3: Failing tests in `test_model.py`.**

```python
OK = dict(name="n", reference="JUICE", partners=["Earth"], start="2024-01-01", stop="2024-02-01",
          conditions=[{"id": "sciqlop_conjunctions.radial_alignment"}])

def test_json_round_trip():
    s = Search(**OK)
    assert Search.model_validate_json(s.model_dump_json()) == s

def test_times_without_zone_are_utc_and_others_are_converted():
    assert Search(**OK).start == datetime(2024, 1, 1, tzinfo=timezone.utc)
    s = Search(**{**OK, "start": "2024-01-01T02:00:00+02:00"})
    assert s.start == datetime(2024, 1, 1, tzinfo=timezone.utc) and s.start.utcoffset() == timedelta(0)

@pytest.mark.parametrize("change", [
    {"stop": "2023-01-01"}, {"partners": []}, {"partners": ["Earth", "Earth"]}, {"partners": ["JUICE"]},
    {"conditions": []}, {"conditions": OK["conditions"] * 2}, {"merge_gap": -1}, {"min_duration": -1},
    {"name": ""}, {"name": "a//b"}, {"match": "some"}, {"stpe": 60}])
def test_bad_searches_are_refused(change):
    with pytest.raises(ValidationError):
        Search(**{**OK, **change})

def test_limit_needs_a_bound_in_order():
    for bad in ({}, {"min": 2, "max": 1}):
        with pytest.raises(ValidationError):
            Limit(**bad)

def test_margin_and_best():
    v = np.array([np.nan, 1.0, 4.0, 9.0])
    np.testing.assert_allclose(Limit(max=5).margin(v), [np.nan, 4, 1, -4])
    np.testing.assert_allclose(Limit(min=2, max=5).margin(v), [np.nan, -1, 1, -4])
    assert (Limit(max=5).best(v), Limit(min=2).best(v), Limit(min=2, max=5).best(v)) == (1, 3, 2)
```

- [ ] **Step 4:** RUN test_model.py. Expected: FAIL, `model` has no `Search`.
- [ ] **Step 5:** Implement `model.py`. `//` is refused in names because it separates catalog paths. `best` with both bounds takes the value nearest the middle.
- [ ] **Step 6:** RUN test_model.py. Expected: PASS.
- [ ] **Step 7:** Commit `feat(sciqlop_conjunctions): package and search model`.

---

### Task 2: Interval algebra

**Files:** Create `intervals.py`. Test: `tests/test_intervals.py`

**Interfaces (Produces):**

```python
@dataclass(frozen=True)
class Span:
    start: float; stop: float
    cut_start: bool = False; cut_stop: bool = False   # cut by the window or by missing data

def spans_within(times: np.ndarray, margin: np.ndarray) -> list[Span]
def intersect(a: list[Span], b: list[Span]) -> list[Span]
def merge(spans: list[Span], gap: float) -> list[Span]
def drop_short(spans: list[Span], duration: float) -> list[Span]   # keeps stop - start >= duration
```

All lists are sorted and non-overlapping. `intersect` keeps the cut flag of the span whose edge is used.

- [ ] **Step 1: Failing tests.**

```python
T = np.arange(6.0)

def test_edges_are_interpolated():
    assert spans_within(T, np.array([-1, 1, 1, -3, -1, -1.])) == [Span(0.5, 2.25)]

def test_window_edges_are_cut():
    assert spans_within(T, np.ones(6)) == [Span(0, 5, True, True)]

def test_missing_data_cuts_and_is_never_bridged():
    m = np.array([-1, 1, 1, np.nan, 1, -1.])
    assert spans_within(T, m) == [Span(0.5, 2, False, True), Span(4, 4.5, True, False)]

def test_a_lone_sample_between_gaps_is_not_an_interval():
    assert spans_within(T, np.array([np.nan, 1, np.nan, -1, -1, -1])) == []

def test_all_missing_or_empty():
    assert spans_within(T, np.full(6, np.nan)) == [] == spans_within(np.array([]), np.array([]))

def test_intersect_keeps_the_flags_of_the_edges_used():
    assert intersect([Span(0, 5, True, False)], [Span(3, 9, False, True)]) == [Span(3, 5)]
    assert intersect([Span(0, 2), Span(4, 6)], [Span(1, 5)]) == [Span(1, 2), Span(4, 5)]
    assert intersect([Span(0, 1)], [Span(1, 2)]) == []

def test_merge_then_drop():
    s = [Span(0, 1), Span(2, 3), Span(9, 10, False, True)]
    assert merge(s, 1) == [Span(0, 3), Span(9, 10, False, True)]
    assert merge(s, 0) == s
    assert drop_short(merge(s, 1), 2) == [Span(0, 3)]
```

- [ ] **Step 2:** RUN test_intervals.py. Expected: FAIL, no module `intervals`.
- [ ] **Step 3:** Implement. Find runs of `margin >= 0` with `np.diff`. An edge is the zero of the straight line between the two samples around it. A NaN or missing neighbour means no interpolation and a cut. Drop zero-length spans.
- [ ] **Step 4:** RUN test_intervals.py. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sciqlop_conjunctions): interval algebra`.

---

### Task 3: Mock orbits and the four conditions

**Files:** Create `conditions.py`, `orbits.py`. Test: `tests/test_conditions.py`

**Interfaces:**
- Consumes: `Condition`, `Evaluation`, `Limit`, `NoParams`, `OrbitLike` (Task 1); `spans_within` (Task 2).
- Produces:

```python
# orbits.py
AU_KM = 1.495978707e8
STEP = 600.0
@dataclass(frozen=True)
class CircularOrbit:                 # an OrbitLike; mock, ignores the frame
    radius_au: float; phase: float; epoch: float = 0.0     # phase in radians at `epoch`

# conditions.py
FRAME = "HCI"
class WindParams(BaseModel):         # extra="forbid"
    wind_speed: float = Field(400.0, gt=0, title="Solar wind speed", json_schema_extra={"unit": "km/s"})
RADIAL_ALIGNMENT, SAME_PLASMA, PARKER_CONNECTION, DISTANCE: Condition
BUILTIN: tuple[Condition, ...]       # the four, in that order
```

`CircularOrbit` angular speed is `2*pi / (365.25 * 86400 * radius_au**1.5)` rad/s, in the x-y plane, `z = 0`.

| Condition | id suffix | label | unit | default limit | params |
|---|---|---|---|---|---|
| `RADIAL_ALIGNMENT` | `radial_alignment` | Radially aligned | deg | max 5 | `NoParams` |
| `SAME_PLASMA` | `same_plasma` | Sees the same plasma | deg | max 5 | `WindParams` |
| `PARKER_CONNECTION` | `parker_connection` | Magnetically connected | deg | max 5 | `WindParams` |
| `DISTANCE` | `distance` | Distance | AU | max 0.1 | `NoParams` |

Descriptions carry the spec's caveats: `parker_connection` is an estimate that ignores magnetic polarity and real wind structure; `distance` is not meant below about 1000 km.

- [ ] **Step 1: Failing tests.** The expected days come from an independent throwaway script (60 s sampling) and agree with the closed form.

```python
DAY = 86400.0
A, B = CircularOrbit(1.0, 0.0), CircularOrbit(0.5, 1.0)
T = np.arange(0, 3 * 365 * DAY, 600.0)

def first_days(condition, ref=A, partner=B, **params):
    e = condition.evaluate(ref, partner, T, condition.params(**params))
    spans = spans_within(T, Limit(max=5).margin(e.value))
    assert len(spans) == 5
    return spans[0].start / DAY, spans[0].stop / DAY

def test_radial():  assert first_days(RADIAL_ALIGNMENT) == pytest.approx((165.194, 170.743), abs=0.01)
def test_plasma():  assert first_days(SAME_PLASMA) == pytest.approx((168.542, 174.091), abs=0.01)
def test_parker():  assert first_days(PARKER_CONNECTION) == pytest.approx((182.230, 187.778), abs=0.01)

def test_plasma_delay_is_the_travel_time_and_is_negative_inwards():
    e = SAME_PLASMA.evaluate(A, B, T[:10], WindParams(wind_speed=400))
    np.testing.assert_allclose(e.partner_times - T[:10], -0.5 * AU_KM / 400, atol=1)

def test_plasma_is_the_same_seen_from_either_side():
    # the partner's interval in A->B is the reference's interval in B->A, within one step
    e = SAME_PLASMA.evaluate(A, B, T, WindParams())
    s = spans_within(T, Limit(max=5).margin(e.value))[0]
    there = np.interp([s.start, s.stop], T, e.partner_times)
    e2 = SAME_PLASMA.evaluate(B, A, T, WindParams())
    back = spans_within(T, Limit(max=5).margin(e2.value))[0]
    np.testing.assert_allclose(there, [back.start, back.stop], atol=600)

def test_distance_is_in_au():
    e = DISTANCE.evaluate(CircularOrbit(1, 0), CircularOrbit(1, np.pi), T[:3], NoParams())
    np.testing.assert_allclose(e.value, 2, rtol=1e-9)

@pytest.mark.parametrize("c", BUILTIN)
def test_missing_positions_give_nan(c):
    nowhere = lambda t, frame: np.full((len(t), 3), np.nan)
    assert np.isnan(c.evaluate(A, nowhere, T[:5], c.params()).value).all()

@pytest.mark.parametrize("c", BUILTIN)
def test_conditions_ask_for_the_inertial_frame(c):
    seen = set()
    spy = lambda t, frame: (seen.add(frame), A(t, frame))[1]
    c.evaluate(spy, spy, T[:5], c.params())
    assert seen == {"HCI"}
```

- [ ] **Step 2:** RUN test_conditions.py. Expected: FAIL, no module `conditions`.
- [ ] **Step 3:** Implement. Angle: `degrees(arctan2(|p x q|, p.q))`, which stays accurate near zero. Same plasma: iterate `lag = (|partner(t + lag)| - |reference(t)|) / V` from 0 until the largest change is under 1 s, at most 50 times; it converges because spacecraft are slower than the wind. A row that hasn't converged is NaN. Parker: rotate each position about z by `+OMEGA * r / V`, with `OMEGA = 2*pi / (25.38 * 86400)`, then take the angle.
- [ ] **Step 4:** RUN test_conditions.py. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sciqlop_conjunctions): radial, plasma, Parker and distance conditions`.

---

### Task 4: 3DView orbits

**Files:** Modify `orbits.py`. Test: `tests/test_orbits.py`

**Interfaces:**
- Consumes: `OrbitError`, `InvalidSearch` (Task 1).
- Produces:

```python
CHUNK = 30 * 86400.0
Samples = tuple[np.ndarray, np.ndarray]                      # epoch seconds, (n, 3) km
Fetch = Callable[[str, float, float, str], Samples | None]   # (body, start, stop, frame)

def interpolate(times: np.ndarray, samples: Samples) -> np.ndarray
class ThreeDViewOrbits:
    def __init__(self, fetch: Fetch = fetch_3dview, coverage: Mapping[str, tuple[float, float]] | None = None,
                 on_chunk: Callable[[], None] = lambda: None)
    warnings: list[str]
    def __call__(self, body: str) -> OrbitLike               # raises InvalidSearch on an unknown body, fetches nothing
def fetch_3dview(body: str, start: float, stop: float, frame: str) -> Samples | None
def bodies_3dview() -> dict[str, tuple[float, float]]        # name -> coverage, from Speasy's inventory
```

`coverage=None` means `bodies_3dview()`.

- [ ] **Step 1: Failing tests**, with a fake `fetch` that records its calls and samples `CircularOrbit` every 600 s over `[start, stop[`.

```python
def test_positions_match_the_source()                    # within 1 km of CircularOrbit, at times off the 600 s grid
def test_chunks_are_fetched_once_per_frame()             # same times twice: no new call; another frame: new calls
def test_every_call_covers_one_aligned_chunk()           # start % CHUNK == 0 and stop - start == CHUNK, before clipping to coverage
def test_nothing_is_fetched_outside_coverage()           # NaN there, and no call entirely outside
def test_a_gap_in_the_samples_is_nan_not_a_straight_line()   # 1 day removed: NaN inside it, finite on both sides
def test_chunk_boundaries_leave_no_gap()                 # times across a boundary are all finite
def test_nan_times_give_nan_positions()
def test_fetch_errors_name_the_body()                    # fetch raises RuntimeError("down") -> OrbitError, .body, "down" in the message
def test_on_chunk_runs_after_each_fetch_and_can_stop_it()    # on_chunk raising Cancelled propagates as Cancelled, not OrbitError
def test_coarse_samples_warn_once()                      # hourly samples: one warning naming the body and "60 min"

@pytest.mark.parametrize("typed, meant", [("Juice", "JUICE"), ("SolarOrbiter", "Solar Orbiter")])
def test_unknown_body_suggests_the_right_name(typed, meant):
    calls, orbits = make_orbits(coverage={"JUICE": (0, 1), "Solar Orbiter": (0, 1)})
    with pytest.raises(InvalidSearch, match=meant):
        orbits(typed)
    assert calls == []

def test_fetch_3dview_asks_speasy_for_km_in_the_frame(monkeypatch):
    # speasy.get_data faked: product "cdpp3dview/JUICE", coordinate_frame="HCI", sampling="600", UTC datetimes;
    # returns float64 km and epoch seconds. None stays None. A unit other than km raises OrbitError.
```

Write the listed one-line tests in full, asserting exactly what each comment says.

- [ ] **Step 2:** RUN test_orbits.py. Expected: FAIL, no `ThreeDViewOrbits`.
- [ ] **Step 3:** Implement.
  - Keep fetched chunks in a dict keyed `(body, frame, chunk index)`. Join the chunks covering the requested times plus one `STEP`, drop duplicate times, then use `np.interp` per axis.
  - A gap is a spacing over twice the median spacing. Times inside it, or outside the samples, are NaN.
  - Warn when the median spacing is over `1.5 * STEP`.
  - Match names case-insensitively and without spaces first, then with `difflib.get_close_matches`.
  - `bodies_3dview` reads `speasy.inventories.flat_inventories.cdpp3dview.parameters`, uses `spz_uid()` as the name, and leaves out uids starting with `Transforms/`.
- [ ] **Step 4:** RUN test_orbits.py. Expected: PASS.
- [ ] **Step 5:** Commit `feat(sciqlop_conjunctions): orbits from 3DView, fetched in 30-day pieces`.

---

### Task 5: Engine

**Files:** Create `engine.py`. Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: Tasks 1 to 3, and any `Callable[[str], OrbitLike]` as the source of orbits.
- Produces:

```python
def find(search: Search, conditions: Mapping[str, Condition], orbits: Callable[[str], OrbitLike],
         now: datetime | None = None) -> SearchResult            # now defaults to the current UTC time
def values(search: Search, conditions: Mapping[str, Condition], orbits: Callable[[str], OrbitLike]
           ) -> dict[str, dict[str, tuple[np.ndarray, np.ndarray]]]   # partner -> condition id -> (times, value)
```

`conditions` is keyed by full id. Event attributes, where `<c>` is the condition's `short_name`, or its full id with `.` replaced by `_` if two conditions of the search share a short name:

| Key | Value |
|---|---|
| `search`, `reference`, `partners` | `str`; partners joined with `", "` |
| `<c>_closest`, `<c>_closest_time` | `float`; ISO 8601 `str` ending in `Z` |
| `<c>_<param>` | the parameter's value |
| `partner_start`, `partner_stop` | ISO `str`, only for a condition with `partner_times` |
| `truncated`, `predicted` | `bool` |

With `match="all"`, keys that depend on the partner (`<c>_closest`, `<c>_closest_time`, `partner_start`, `partner_stop`) are prefixed with the partner's name, spaces replaced by `_`, then `_`.

- [ ] **Step 1: Failing tests.** Fixtures: `orbits = {"R": CircularOrbit(1, 0, T0), "A": CircularOrbit(0.5, 1, T0), "B": CircularOrbit(0.72, 5.4, T0)}.__getitem__`, with `T0` = 2024-01-01 UTC, and `CONDITIONS = {c.id: c for c in BUILTIN}`.

```python
def test_radial_events_and_attributes()
    # R with A, one year: first event starts at day 165.194 and stops at 170.743 (abs 0.01 day); closest < 0.01 deg;
    # attributes hold exactly the documented keys; truncated is False
def test_plasma_events_carry_the_partner_interval()
    # partner_start == start - 0.5 AU / 400 km/s, within 2 s; same_plasma_wind_speed == 400.0
def test_any_gives_each_partner_its_own_events()          # union of the two single-partner searches, sorted by start
def test_all_gives_only_the_overlap()                     # max=60: equals intersect() of the two single-partner results; keys "A_radial_alignment_closest", "B_..."
def test_conditions_are_combined_with_and()               # radial max=20 and parker max=20: equals the intersection of both alone
def test_merge_gap_then_min_duration()
def test_window_edge_marks_truncated()                    # window starting at day 168
def test_event_ending_after_the_day_of_the_search_is_predicted()   # now = day 169 -> first event True; now = day 400 -> False
def test_failed_partner_is_reported_and_others_are_searched()      # OrbitError for B: A's events, failed == ("B",), a warning naming B
def test_failed_reference_or_every_partner_raises()       # OrbitError
def test_all_needs_every_partner()                        # match="all" and B fails -> OrbitError
def test_no_orbit_at_all_warns()                          # reference NaN over the window: events == (), warning "R: no orbit from 2024-01-01 to ..."
def test_missing_stretch_is_reported_once()               # hole of 10 days in A, two conditions, same_plasma included: one warning for A
def test_bad_search_is_refused_before_any_orbit()         # unknown condition id, unknown parameter, wind_speed=-1:
                                                          # InvalidSearch naming the field, and the orbit source is never called
def test_condition_of_another_plugin()                    # Condition("other.my_angle", ...) in the mapping gives events, key "my_angle_closest"
def test_broken_condition_is_named()                      # evaluate raises ValueError, or returns shape (n, 2): ConjunctionError with its id
def test_two_conditions_with_the_same_short_name_keep_both_values()
def test_ten_years_of_one_pair_stay_fast()                # radial, 10 years: under 5 s
def test_values_gives_each_number_against_time()          # keys, lengths, and value equal to evaluate()
```

Write each in full, asserting exactly what its comment says.

- [ ] **Step 2:** RUN test_engine.py. Expected: FAIL, no module `engine`.
- [ ] **Step 3:** Implement as small functions, in this order: resolve conditions (validate ids and params, fill default limits); build times `start, start + STEP, ..., stop`, always including `stop`; evaluate one partner; spans of one partner = `intersect` over its conditions; `match="all"` = `intersect` over partners; `merge`; `drop_short`; build events.
  - Wrap each orbit in a recorder that notes the stretches of requested finite times that came back NaN. After the search, join stretches less than one day apart and write one warning each: `"{body}: no orbit from {start} to {stop}"`, dates as `YYYY-MM-DD`.
  - The closest value is taken over the samples inside the event plus the values interpolated at its two edges, so an event shorter than a step still has one.
  - "Day of the search" is the end of `now`'s UTC day.
  - `InvalidSearch`, `OrbitError` and `Cancelled` pass through unwrapped; any other exception from `evaluate` becomes a `ConjunctionError` with the condition's id, chained.
- [ ] **Step 4:** RUN. Expected: every test so far passes.
- [ ] **Step 5:** Commit `feat(sciqlop_conjunctions): search engine`.

---

### Task 6: Catalog

**Files:** Create `catalog.py`. Modify `model.py` (`SearchResult.save`). Test: `tests/test_catalog.py`

**Interfaces (Produces):**

```python
DEFAULT_PROVIDER = "Catalogs (cocat-rs)"
def save_result(result: SearchResult, path: str | None = None, replace: bool = False) -> str   # the path used
# model.py, imports catalog inside the method:
def save(self, path: str | None = None, replace: bool = False) -> str
```

- [ ] **Step 1: Failing tests** against the real `SciQLop.user_api.catalogs` with an in-memory provider. Copy `_IsolatedDummyProvider` and its fixture from `../SciQLop/tests/test_catalog_user_api.py`, and use `pytest.importorskip("SciQLop")`.

```python
def test_saved_events_read_back_with_their_attributes()   # start, stop, and every attribute equal after catalogs.get
def test_default_path_uses_the_search_name()              # catalogs replaced by a fake: "Catalogs (cocat-rs)//JUICE alignments"
def test_existing_catalog_is_kept_unless_replace()        # FileExistsError mentioning replace=True, events unchanged; then replace=True works
def test_an_empty_result_is_refused()                     # ConjunctionError, "found nothing", and the catalog is not created
def test_an_empty_result_can_replace()                    # replace=True on an existing catalog empties it: a re-run may find nothing
```

- [ ] **Step 2:** RUN test_catalog.py. Expected: FAIL, no module `catalog`.
- [ ] **Step 3:** Implement. A catalog exists if `catalogs.get(path)` doesn't raise `KeyError`. Save with `catalogs.save(path, [(start, stop, attributes), ...])`.
- [ ] **Step 4:** RUN test_catalog.py. Expected: PASS.
- [ ] **Step 5: Check the real provider.** The dummy provider accepts any value, cocat may not. With the bundled `sciqlop_cocat` plugin's own test fixtures (`../SciQLop/tests/sciqlop_cocat/test_catalog_service.py`) as a model, add `test_cocat_keeps_every_attribute`, which saves one event and compares the attributes. If cocat changes a type, convert it in `catalog.py`, not in the engine.
- [ ] **Step 6:** Commit `feat(sciqlop_conjunctions): save results as a catalog`.

---

### Task 7: API, `activate` and CI

**Files:**
- Create: `api.py`. Modify: `__init__.py`, `plugin.json` (`provides`), `.github/workflows/compat.yml`, `README.md`
- Test: `tests/test_api.py`, `tests/test_plugin.py`, `tests/test_live.py`

**Interfaces (Produces):**

```python
class ConjunctionsApi:
    Search, Limit, Condition, Evaluation, CircularOrbit      # re-exported classes
    def __init__(self, extension_point)
    def condition(self, id: str, min: float | None = None, max: float | None = None, **params) -> ConditionUse
    def __getattr__(self, name: str)                         # c.radial_alignment(max=5) == c.condition("radial_alignment", max=5)
    def conditions(self) -> list[Condition]
    def register_condition(self, condition: Condition) -> Condition
    def bodies(self) -> dict[str, tuple[datetime, datetime]]
    def find(self, search, orbits=None, progress: Callable[[float], None] | None = None,
             cancel: Callable[[], bool] | None = None) -> SearchResult
    def values(self, search, orbits=None) -> dict[str, dict[str, SpeasyVariable]]
def activate(ctx) -> ConjunctionsApi
```

- `condition` accepts a full id, or a short name when only one condition has it. Otherwise it raises `InvalidSearch` listing the candidates. With neither `min` nor `max`, the limit stays `None`.
- `__getattr__` raises `AttributeError` for unknown names, so `hasattr` and tab completion behave. `__dir__` lists the short names.
- `ConjunctionsApi` must not be a `QObject`. SciQLop proxies `QObject` plugins in notebooks and runs their calls on the GUI thread, so a search would freeze the window.
- `find` logs each warning with `logging`.
- Progress goes from 0 to 1 over `(1 + partners) * chunks in the window`, never goes down, and ends at 1. `cancel` is checked after each fetched piece and raises `Cancelled`.
- `activate` declares the extension point with `ctx.extension_point("sciqlop_conjunctions.conditions", Condition, doc=...)`, contributes `BUILTIN`, and returns the API.
- `register_condition` uses `on_main_thread` and `contribute_taking_over`. Read the owner before hopping threads.

- [ ] **Step 1: Failing tests.** `test_api.py` uses a tiny fake extension point (`list()`, `find()`) and `CircularOrbit`. `test_plugin.py` uses the real `PluginContext("sciqlop_conjunctions", "0.1.0", None, frozenset())` with a `qapp`, and removes the extension point from `extensions._EXTENSION_POINTS` afterwards.

```python
# test_api.py
def test_short_names_build_condition_uses()
def test_unknown_and_ambiguous_names()                    # InvalidSearch from condition(), AttributeError from getattr
def test_find_runs_end_to_end_on_mock_orbits()
def test_progress_is_monotonic_and_ends_at_one()
def test_cancel_stops_the_search()                        # Cancelled after the first piece, one fetch made
def test_values_are_speasy_variables()                    # shape (n, 1), UNITS "deg", name "Angle"
# test_plugin.py
def test_activate_contributes_the_four_conditions()
def test_the_api_is_handed_to_notebooks_unproxied()       # from a worker thread, main_thread_safe(api) is api
def test_plugin_json_matches_the_code()                   # assert_provides_matches(...)
def test_register_condition_from_another_thread_and_twice()   # works, second call replaces the first
def test_core_modules_import_without_sciqlop_or_qt()      # subprocess: import engine and conditions, then no "SciQLop" or "PySide6" in sys.modules
```

  `__init__.py` must therefore import SciQLop only inside `activate`.

- [ ] **Step 2:** RUN test_api.py and RUN test_plugin.py. Expected: FAIL, no module `api`.
- [ ] **Step 3:** Implement `api.py` and `__init__.py`. In `plugin.json`, `provides` lists the extension point under `"extension_points"` and the four ids under `"sciqlop_conjunctions.conditions"`.
- [ ] **Step 4:** RUN. Expected: everything passes.
- [ ] **Step 5: Live test** in `test_live.py`, marked `live`: JUICE and Earth, radially aligned within 5 degrees, 2024-01-01 to 2024-03-01, on real orbits. Assert that it runs, that positions are finite, and that JUICE's distance to the Sun stays between 0.5 and 2 AU. **It can't pass while 3DView is down.** Leave it unrun and say so; the comparison with a published alignment is a release step.
- [ ] **Step 6: CI.** In `compat.yml`'s smoke, accept a module with `activate` as well as `load`:

```python
assert hasattr(mod, "activate") or hasattr(mod, "load"), f"{plugin_pkg} has no activate() or load()"
...
if hasattr(mod, "activate"):
    from SciQLop.components.plugins.backend.loader.context import PluginContext
    result = mod.activate(PluginContext(plugin_pkg, "0", mw, frozenset()))
else:
    result = mod.load(mw)
```

  Then run `../SciQLop/.venv/bin/python -m pytest .github/scripts`. Expected: PASS.
- [ ] **Step 7: README.** Add a "Conjunctions" section after the MSA one: what it does in two sentences, the notebook example from the spec, how to register a condition, and the limits (10-minute step, solar wind only, constant wind speed).
- [ ] **Step 8:** Commit `feat(sciqlop_conjunctions): notebook API and plugin entry point`.
- [ ] **Step 9: Try it in SciQLop.** Start SciQLop with temporary `XDG_CONFIG_HOME` and `XDG_DATA_HOME`, offscreen, with the plugin's folder in `extra_plugins_folders`. Check in the log that it is active. Run a search on `CircularOrbit` orbits through `plugins.sciqlop_conjunctions` and save it. Read the catalog back. Report what was seen.

---

## Before release (not part of this plan)

1. 3DView is back: run the live test with `CONJUNCTIONS_LIVE=1 ... -m live`, and time a three-year search.
2. Compare one search with a published alignment.
3. Then step 2, the UI, starting with its own design.
