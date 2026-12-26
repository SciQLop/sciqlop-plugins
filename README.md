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

Ion spectra of the Mass Spectrum Analyzer of BepiColombo/Mio, and the densities and temperatures fitted to them.

The data is not public: ask the MSA team at LPP for a login, and enter it in *MSA → Data server login*.

Everything starts from the *MSA* menu, in the toolbar or in the Tools menu.

1. Choose a flyby at the top of the menu. The last one is chosen at first.
2. *Spectra* opens the energy flux or the counts of the four species (H⁺, He²⁺, heavies, all ions), with the same colours.
3. *Fitted moments* opens the flux of a species above its density and the temperatures of its core and of its hotter ions.
   A dot is a record with an accepted fit.
4. *Compare fit models* draws the six models over each other, to see where the choice of a model matters.
5. *Fit inspector* shows one spectrum at a time, with the points the fit used, every model tried and why it was kept or rejected.
   From a panel, right-click on a curve then *MSA → Inspect the fit at …* opens the spectrum of that time next to it.
   A red line marks it in the panel: drag it to see the others.
   *Export day…* writes the accepted fits to a CSV file, with their errors and the density and temperature of each population.
6. *How the moments are computed* explains the method and its limits.

The moments come with error bars, drawn by SciQLop 0.15. The Inspector says when the data does not fix a value;
*MSA → How the moments are computed* tells what the bars include.

The *Noise floor* of the products and of the Inspector says which points are trusted: 30 counts and more by default, which is
3 ions and more. In a faint plasma, choose *None, a background is fitted*: it uses every energy step, tells a background from cold
ions, and does not invent a cold core as a floor does.

The products are also in the product tree, under `speasy/archive/BepiColombo/MSA` and `msa/moments_fit`, and the flybys
are in the catalogs. Heavies are treated as O⁺ and all ions as protons, so their moments are approximate.

Dependencies: `speasy`

### Conjunctions

Finds when spacecraft are radially aligned, see the same plasma, wind from the same source or the same CME, are magnetically
connected or are close to each other, and saves the intervals as a catalog. Needs SciQLop 0.15.

**Without code**: open *Conjunctions* from the toolbar or the View menu.

1. Choose a reference and one or several partners. Type the first letters of a name to find it, or add the usual solar wind
   spacecraft at once.
2. Choose the period and the conditions. An event is found when all the conditions hold.
   *More options* joins events that are close, leaves out short ones, or looks up the measured wind. There too, *Only during* keeps the
   conjunctions that overlap an event of a catalog, yours or AMDA's, for example a list of CMEs: type words of its name or folder to find it.
3. *Find conjunctions*. Click an event to see why it was found: the curve, the limit, and the event in blue. A map seen from above
   the Sun shows where the spacecraft are, with their Parker spirals. The sentence above the curve says how far apart they are, and
   the Carrington longitude and rotation where each field line leaves the Sun, to look for its source on a synoptic map.
   With several events, a timeline shows them over the whole period. *View* hides the timeline or the map. *Notes* lists the dates without
   a known orbit.
4. *Plot the data* opens a panel with the magnetic field, speed and density of the solar wind at each spacecraft. The length of a
   vector, such as |B|, is in grey. A partner that sees
   the plasma days later is shifted by that time, so the two can be compared. The event is in blue. Rows are
   empty when the instrument was off, and events over 30 days are drawn from hourly data. Near the Earth the field may be in GSE, whose
   X and Y are opposite to R and T: the axis says so.
   *Show in a plot panel* sets the time range of one of your own plots instead.
   The measured wind comes after the events, which can already be used: *Skip* it, or *Look up the wind* later.
   An empty plot says whether nothing was measured or CDAWeb does not answer.
5. Untick the events you do not want, name the catalog and save it. *Tick* keeps those of one partner, or those that hold with
   the measured wind.

**The same CME at several spacecraft**: choose a reference, then *Find the same CMEs*, *From the usual lists*. It uses your partners and dates, or, without
partners, all the spacecraft that have a list of CMEs. Each event is a CME of the reference, with its own times and those at the partner.
The column *Same CME* says how the two are linked:

- *by hand (LineupCAT)*: its authors linked them, for Parker Solar Probe, Solar Orbiter, BepiColombo, Stereo-A and Wind, 2020 to 2024;
- *possible: arrival time fits*: the CME arrives when one of 300 to 1000 km/s would, give or take 12 h. **About half of these are
  coincidences** (measured from 2020 to 2024, with spacecraft up to 35 degrees apart), so check them: *Plot the data* helps.
  *Tick*, *Those linked by hand* leaves them out.

The lists are HELIO4CAST's ICMECAT, one per spacecraft, and LineupCAT. They are public catalogs of CoCat: sign in from the Catalogs pane.
Their authors ask to be contacted before you publish results made with them.

*From another list…* does the same with a catalog of your choice for the CMEs of the reference. It needs the start and the stop of each
CME. If it mixes spacecraft, each event must name its own in an attribute `spacecraft`, and only those of the reference are used. A link
of LineupCAT goes to the CME of your list that starts the closest to it, at most 12 h away. In the condition *Sees the same CME*, you can
also choose a catalog for each partner, change the speeds and the largest angle, or add other conditions.

**Wind from the same source**: this condition finds when two spacecraft see winds that left the same place on the Sun, at most 2 days apart,
as [Dakeyo et al. (2026)](https://doi.org/10.3847/1538-4357/ae80a4) did for Parker and Solar Orbiter. It is not the same plasma. It only uses
the orbits and a constant wind speed, without a model of the corona. It finds the 14 dates they list below 0.25 au, but **not the same hours**.
With the measured wind, the column *Winds alike* counts the hours when the two winds have the same polarity, a mass flux within a factor 2 and
a plausible acceleration. No event is removed: *Tick*, *Those with winds alike at times* leaves out those with none. The acceleration is not tested when one is less
than twice as far from the Sun as the other. Hours close to a CME do not count as alike if the lists of HELIO4CAST are there, otherwise the text says
*CMEs not checked*.

*Recent searches* brings a search back, also after a restart. *Open a catalog* brings back a catalog that was saved here, by you or
by a colleague: its events as they are now, the search, the curves and the map.

**From a notebook**:

```python
c = plugins.sciqlop_conjunctions
search = c.Search(name="JUICE alignments", reference="JUICE",
                  partners=["Solar Orbiter", "Parker Solar Probe"],   # any of them; match="all" for all at once
                  start="2024-01-01", stop="2026-12-01",
                  conditions=[c.radial_alignment(max=5)])             # several conditions must all hold
result = c.find(search)
result.save()          # a catalog named after the search
c.same_cme(max=35, catalogs={"JUICE": "Catalogs (cocat-rs)//My catalogues//CMEs at JUICE"})   # a condition, with a list of yours
c.values(search)       # the angles against time, to see why an event was found
c.bodies()             # what can be searched, and when
c.load("Catalogs (cocat-rs)//JUICE alignments")   # a saved catalog, with its search and its curves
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

- "Radially aligned" is the full angle, latitude included, up to 10 degrees unless you change it. Published lists often compare
  longitudes only: that is `c.longitude_difference(max=5)`, with `c.latitude_difference(max=15)`. Either one finds all 168 alignments from 1976 to 2022 listed by
  [Telloni (2023)](https://doi.org/10.1016/j.jastp.2022.105999); a limit of 5 degrees finds 132 of them.
- A search looks every 10 minutes, so shorter events can be missed. Orbits have a point every hour, or every 10 minutes near a planet.
- It is meant for the solar wind, not for close conjunctions around a planet.
- The magnetic connection is a Parker spiral, and the wind has the same speed everywhere: 400 km/s unless you change it.
  Give a range when you don't know it: `c.parker_connection(wind_speed=300, wind_speed_max=600)`. An event is found if any speed
  of the range works, and it says which speed it needs as it starts and as it stops, to compare with a measurement.
- `c.with_measured_wind(result)`, or the box in the panel, adds the speed measured at each spacecraft (hourly data from CDAWeb),
  and the angle it gives. No event is removed: the table says when the measured wind does not agree. It is one median speed per
  event, so be careful with long events.
  Parker Solar Probe often has no hourly speed near perihelion: its SPAN-i instrument is used for these events, and the table says so.
- The foot of a field line assumes that the wind kept the same speed since the Sun, so expect an error of about 10 degrees. The
  speed is the measured one if you asked for it, or else the one of the search, or 400 km/s. For the same plasma, it is the speed
  that goes from one spacecraft to the other. For winds from the same source, it is always the one of the search. Catalogs have it all: `reference_footpoint_carrington_longitude_deg` and so on.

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
