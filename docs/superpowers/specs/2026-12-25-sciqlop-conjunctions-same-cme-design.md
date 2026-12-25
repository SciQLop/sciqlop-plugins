# Conjunctions: the same CME at several spacecraft

**Asked for:** a shortcut to find all the intervals when the partners see the same CME as the reference, from compatible catalogs.

## What the user gets

- A condition, **Sees the same CME**. An event is a CME of the reference's list, whole, with its own times. It also says when the
  partner sees it. It combines with the other conditions, *Only during*, any or all partners, saving and reopening.
- A button, **Same CMEs**, that fills the form: this condition alone, the partners that have a list when none is chosen, and a period
  that the lists cover. The user then presses *Find conjunctions*.
- Each event says how it is linked: **by hand** (HELIO4CAST LineupCAT) or because the **arrival time fits**.
- In the condition's box, the list used for each spacecraft, and another one can be chosen.

## Compatible catalogs

One catalog per spacecraft, whose events are the CMEs it saw. By default `.../ICMECAT/<spacecraft>`, public on the CoCat server
(sign-in needed). The Earth uses Wind's list and Venus that of Venus Express. Any other catalog can be chosen.

## How two CMEs are linked

1. By hand: LineupCAT gives both the same `lineupcat_id`. A row is found in a list by its spacecraft and start time (all 231 agree).
2. Otherwise the arrival fits: the time between the two starts is that of a CME of 300 to 1000 km/s over the difference of distance to
   the Sun, give or take 12 h. The nearest to the typical travel time is kept. A partner's CME linked by hand to another CME of the
   reference is not a candidate.

Default limit: 35 degrees between the spacecraft, as Salman et al. (2020).

Measured on ICMECAT 2.3 against LineupCAT 3.0, 2020-04 to 2024-12, five spacecraft, before writing any code: this rule finds 90 of the
101 pairs linked by hand within 35 degrees. Shifting one list by 11 to 20 days, about one match in four remains, by chance.

Measured again with the code as written, on what the user sees: 192 events linked by hand and 149 by arrival time (each pair counts at
both spacecraft). Without the CMEs linked by hand, shifted lists still give 74 +/- 10 matches: **about half of the events linked by
arrival time are coincidences**. So they are called possible, and the panel says it. Using the measured speed of each CME did not do
better than a fixed range.

## Another list for the reference

A button next to the shortcut opens the catalog picker for the reference, and the choice stays visible in the condition. Two things differ
from ICMECAT in lists found on AMDA: other authors see the same CME start up to some hours apart, so links by hand go to the nearest start
within 12 h; and one catalog mixes 13 spacecraft, so only the events whose attribute `spacecraft` names the reference are kept. With
AMDA's `ICME_multi-catalog` in place of ICMECAT, Wind gives the same 24 events from April 2020 to October 2022, 17 of them by hand.

## Approaches considered

- **A condition of the engine** (chosen): everything built around conditions works. The engine learns that a condition can hold only
  during listed intervals.
- A separate search with its own results: simpler matching code, but the map, table, saving and combining have to be done again.
- LineupCAT alone: reliable, but five spacecraft, 2020 to 2024, and only 111 pairs.

## Not done

Lists that mix several spacecraft in one catalog, LINKCAT (five usable pairs), remote observations of the CME.
