# SciQLop Plugins

A bundle of plugins for [SciQLop](https://github.com/SciQLop/SciQLop). Each plugin is built as an independent wheel and published as a GitHub release artifact.

## Plugins

### CDF Workbench

A multi-function CDF file explorer — a Swiss army knife for inspecting, understanding, and plotting data from CDF files.

- Structure tree with sparkline thumbnails and health badges
- Variable inspector with ISTP attributes and clickable DEPEND links
- Data preview (time series / spectrogram) respecting DISPLAY_TYPE and SCALETYP
- Data quality reporting (fill %, out-of-range %, epoch gaps)
- ISTP conformance via [AstraLint](https://github.com/SciQLop/AstraLint)
- Plot to SciQLop panels via Speasy's CDF codec
- Multi-file tabs, drag-and-drop, search/filter

Dependencies: `pycdfpp`, `httpx`, `matplotlib`

### MSA BepiColombo

MSA instrument data access and quick-look panels for the BepiColombo/MMO mission.

- Data access via Speasy inventory
- Quick-look visualization panels

Dependencies: `speasy`

### Conjunctions

Finds when spacecraft are radially aligned, see the same plasma, are magnetically connected or are close to each
other, and saves the intervals as a catalog. Needs SciQLop 0.15. For now it is used from a notebook:

```python
c = plugins.sciqlop_conjunctions
search = c.Search(name="JUICE alignments", reference="JUICE",
                  partners=["Solar Orbiter", "Parker Solar Probe"],   # any of them; match="all" for all at once
                  start="2024-01-01", stop="2026-12-01",
                  conditions=[c.radial_alignment(max=5)])             # several conditions must all hold
result = c.find(search)
result.save()          # a catalog named after the search
c.values(search)       # the angles against time, to see why an event was found
c.bodies()             # what can be searched, and when
```

`c.conditions()` lists the conditions with their parameters. To add yours, give a function that returns one number
per time:

```python
import numpy as np

def heliocentric_distance_difference(reference, partner, times, params):
    r, p = (np.linalg.norm(orbit(times, "HCI"), axis=1) for orbit in (reference, partner))   # km
    return c.Evaluation(np.abs(r - p) / 1.496e8)

c.register_condition(c.Condition(
    id="mine.same_distance", label="Same distance to the Sun", description="", quantity="Distance difference",
    unit="AU", default_limit=c.Limit(max=0.05), evaluate=heliocentric_distance_difference))
```

A plugin contributes its conditions to the `sciqlop_conjunctions.conditions` extension point instead.

Limits to know:

- Orbits have one point every 10 minutes, so shorter events can be missed.
- It is meant for the solar wind, not for close conjunctions around a planet.
- The wind speed is a constant (400 km/s unless you change it), and the magnetic connection is a Parker spiral.

Dependencies: `speasy`

## Installation

Install from the SciQLop AppStore, or manually:

```bash
# from a release
uv pip install https://github.com/SciQLop/sciqlop-plugins/releases/download/v0.1.0/sciqlop_cdf_workbench-0.1.0-py3-none-any.whl
uv pip install https://github.com/SciQLop/sciqlop-plugins/releases/download/v0.1.0/sciqlop_msa-0.1.0-py3-none-any.whl
```

## Development

Each plugin lives in its own directory with a `pyproject.toml`:

```
cdf_workbench/
├── pyproject.toml
└── cdf_workbench/
    ├── __init__.py
    ├── plugin.json
    └── ...
sciqlop_msa/
├── pyproject.toml
└── sciqlop_msa/
    ├── __init__.py
    ├── plugin.json
    └── ...
```

On tag push (`v*`), the CI builds a wheel per plugin and attaches them to a GitHub release.
