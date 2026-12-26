# Conjunction finder: wind from the same source on the Sun (built on 2026-12-26)

Asked by Vincent Génot: can the plugin find the conjunctions of Parker and Solar Orbiter of Dakeyo et al. 2026
(https://doi.org/10.3847/1538-4357/ae80a4, free at https://arxiv.org/abs/2605.01511), whose list is not published?

## Decided with Vincent on 2026-12-26

- Built: the condition (5 deg and 2 days by default, both adjustable) and the checks on the measured wind (polarity, mass flux,
  acceleration, CMEs left out). A check gives a column, it never removes an event. No limit on the distance.
- Set aside, not to spread too thin: the PFSS model (the Connect Tool of IRAP) and Tsyganenko 96 (the CST of 3DView).

## Measured with what is built

From 2020-09-20 to 2024-10-10, Parker below 0.25 au, 400 km/s: 16 events, 591 h, with the 14 dates of their Table 1.
The checks were tried without the lists of CMEs. The two events they do not list have 0 of 20 h (2021-01-22) and 1 of 23 h (2021-04-28)
alike. 13 of the 14 others have some hours alike, all but 2022-09-06 (0 of 18 h, they have 6 h). The hours still differ from theirs: 19 h
for 0.5 h on 2021-08-11, 6 h for 68.5 h on 2023-06-21.

Density at Parker: the hourly data agree with the plasma noise that the paper uses (median ratio 0.99). SPAN-i agrees below 0.15 au only
(1.1 to 0.93, then 0.6), so it fills the gaps of the density up to there, and those of the speed up to 0.25 au.

## What the paper does

It does not look for the same plasma, nor for a radial alignment. Two spacecraft match when the wind each one sees left **the same place on
the Sun**, less than 2 days apart. Every 30 minutes, for Parker below 0.25 au:

1. The measured wind is followed back to 2.5 solar radii, with its acceleration, then to the photosphere with a PFSS model of the magnetic
   field (one ADAPT-GONG map every 6 hours).
2. Same source: feet closer than 5 deg, plus 0 to 4 deg for a slow wind; same polarity; field at the photosphere within a factor 2;
   expansion factor within 3/4 to 4/3.
3. Same kind of wind: density and radial field fall about as 1/r2 (powers 1.5 to 2.5), temperature falls with a power of 0 to 2, mass flux
   within a factor 2, speed gain within -128 to +256 km/s per tenfold distance.
4. CMEs are removed with ICMECAT, from 24 h before to 15 h after.

The 548 "alignments" are 548 slots of 30 minutes, 274 hours in all, in 13 of 16 passages of Parker, from 2020-09 to 2024-10.

## Measured with a first version

Steps 1 and 2 with orbits only: a constant speed (330 km/s at Parker, 430 at Solar Orbiter), no field model, feet compared at 2.5 solar
radii, at most 5 deg apart, departures at most 2 days apart. Compared with the 14 dates of their Table 1 that their method finds:

| Within one day | their dates found | random dates in the same passages |
|---|---|---|
| Same source, first version | 14 of 14 | 4.7 +/- 1.8 |
| Radially aligned, 10 deg (exists) | 13 of 14 | 3.0 +/- 1.5 |
| Sees the same plasma, 5 deg (exists) | 12 of 14 | 2.5 +/- 1.5 |

- The dates are not what separates the methods, the hours are: the first version keeps 597 h, 15 % of the time below 0.25 au, and "same
  plasma" 68 h. The paper keeps 274 h, after steps 2 to 4 and the gaps in the data.
- The speed hardly matters: 14 of 14 as well with 330 or 400 km/s at both.
- Four more dates of the table have no data below 0.25 au. The last one, 2021-04-29, is found here and not by them.
- Their 548 slots cannot be checked one by one without the list. Asking the authors for it is the best next test.

## Proposal, as sent to Vincent

1. **A condition "Wind from the same source"**, steps 1 and 2 without a field model. It fits the present conditions: for each time of the
   reference, the partner's time with the closest foot, among those whose wind left within 2 days. Parameters: the two speeds, the days.
   *Look up the wind* would then use the measured speeds. About 40 lines.
2. **Checks on the measured wind** (step 3 and the polarity), as columns and as a way to tick events. The data are already downloaded for
   *Plot the data*. CMEs can be left out with the lists of *Sees the same CME*.
3. **The field model** only if 1 and 2 are not enough. It needs a PFSS package and magnetograms, which SciQLop does not ship, and the
   authors themselves put 5 deg of uncertainty on it.

## Magnetic connections

- In the solar wind it exists: *Magnetically connected*, a Parker spiral, with the measured speed if asked.
- In the magnetosphere it does not. With Tsyganenko 96, the foot of the field line through each spacecraft is compared at the ionosphere. It
  needs a package for the model and the solar wind at each time. Tracing only where a cheap geometric test leaves a chance avoids a
  database of all the feet, such as the one of 3DView, which must be computed again (error in the definition of GSE, says Vincent). Not
  measured: how long one search takes.
