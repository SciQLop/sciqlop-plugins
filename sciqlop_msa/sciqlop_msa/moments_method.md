# MSA ground-fit moments

This page explains how the plugin computes the MSA ion moments: density, core temperature and hot temperature. The **Inspector** tab shows each step on real records.

## Why fit on the ground

The MSA L2pre files carry onboard moment variables, but they are empty for the archived flybys: the flight computation was misconfigured. So the plugin rebuilds the moments from the energy spectra, by fitting model distributions to them. The method follows the LPP internship report by Diane Kara Youssef (2026).

## Input data

The plugin reads one L2pre variable per species from the LPP archive, through Speasy:

| Species | Variable | Mass A (u) | Charge q |
|---|---|---|---|
| H⁺ | `diff_dir_en_flux_h_plus` | 1.00728 | 1 |
| He²⁺ (alphas) | `diff_dir_en_flux_alphas` | 4.0026 | 2 |
| Heavies | `diff_dir_en_flux_heavies` | 16 (O⁺ proxy) | 1 |
| Total | `diff_dir_en_flux_total` | 1.00728 (proton equivalent) | 1 |

Each record is a differential directional energy flux F, in cm⁻² s⁻¹ sr⁻¹ eV⁻¹, on 64 energy steps. When a day has several reprocessed versions of the same file, only the newest is used.

The energy table is in volts, that is energy per charge. An ion of charge q at E volts has a kinetic energy of q·E eV. Everything below uses that kinetic energy, so the alphas see twice the table energies.

## From flux to phase-space density

The models describe the phase-space density f, in s³ m⁻⁶. Each flux point is converted with:

**f = m² F / (2 E²) × 10⁴**

where m is the ion mass in kg and E the kinetic energy in J. The factor 10⁴ converts cm⁻² to m⁻².

## From counts to ions

MSA does not send its number of ions N, but the square root of it, rounded to an integer n. The files then hold 13 n² counts: 13, 52, 117, 208 and so on. So **13 counts are 1 or 2 ions**, 52 are 3 to 6, 117 are 7 to 12.

This was checked on the data: where the signal is steady, the share of energy steps with n = 0, 1, 2 and 3 is the one of random numbers of ions, within 1 % on 2024-09-04. One ion is worth a flux of about **1.36·10⁴** on every energy step (up to 1.49·10⁴ at some energies). The plugin gets the ions from the flux with this number.

## Which points a fit uses

The **Noise floor** choice, on each moment product and in the Inspector, decides it:

| Choice | Points used |
|---|---|
| 30 counts or more | flux of 3·10⁴ and more, that is 3 ions or more. The default |
| 117 counts or more (original) | flux of 10⁵ and more, that is 7 ions or more. The limit of the original method |
| None, a background is fitted | every energy step, those without any ion included |

With the first two, a point must also be finite and positive, and a record with fewer than **6** usable points is not fitted.

**A floor misleads in a faint plasma.** Close to the floor, it keeps the points that random counting pushed up and drops the others. The low energies then look too high, and the fit explains them with a cold core. This was measured by simulating spectra from 91 real ones of 2024-09-04 that hold a single population, so no colder core:

| Choice | Core at less than half the true temperature | Density, compared with the true one |
|---|---|---|
| 30 counts or more | 83 % of the fits | 2.5 times |
| 117 counts or more (original) | 62 % | 1.9 times |
| None, a background is fitted | 2 % | 0.99 times |

What to use depends on how many ions the peak of the spectrum holds. Above about 100 (a flux of 10⁶), the three choices agree within about 10 %. From 20 to 100, the floor of 30 counts gives the right core, and a density about 20 % too high. Below 20 ions (a flux of 3·10⁵), prefer the fitted background.

## Fitting a background

A background gives about the same number of ions on every energy step. A plasma does not. So the last choice fits both together:

**ions expected at each step = background + those of the populations**

1. Each step is compared with the ions expected there, using the probabilities of random numbers of ions, and of the rounding made on board. A step without any ion counts as much as the others.
2. The models are not perfect either: on bright spectra they miss the points by about **25 %**. That is added to the error of each point, or the peak of a bright spectrum would decide alone.
3. A background alone is fitted first, then one Maxwellian and two Maxwellians, each with a background. Each parameter has to earn its place (Bayesian information criterion). If the background alone does as well, the record holds no plasma.

So cold ions are only reported when the lowest energies hold more ions than the background seen at all the others. On simulated spectra of a hot plasma over a background, none of 180 got a false cold core. Real cold ions as numerous as the hot ones were always found; those hidden in the background, five times fewer, once in three.

Nothing in this fit depends on the number of energy steps or directions. The 3D distributions MSA will send from orbit can be fitted the same way, with a bulk velocity: one of the tests of the plugin does it on a simulated one.

## The models

Densities n are in cm⁻³ and temperatures T in eV.

**Maxwellian:** f(E) = n (m / 2πkT)<sup>3/2</sup> exp(−E / kT)

**Kappa:** f(E) = n (πκθ²)<sup>−3/2</sup> · Γ(κ+1) / Γ(κ−½) · (1 + v² / κθ²)<sup>−(κ+1)</sup>, with θ² = (2κ−3)/κ · kT/m and v² = 2E/m.

A kappa distribution has a power-law tail; it tends to a Maxwellian when κ grows large.

The plugin offers five models:

| Model | Populations |
|---|---|
| Maxwellian | one Maxwellian |
| Kappa | one kappa |
| Maxwellian + kappa | a Maxwellian and a kappa |
| 2 Maxwellians | two Maxwellians |
| 2 Maxwellians + kappa | two Maxwellians and a kappa |

## How one fit runs

With a noise floor, every fit is a least-squares fit of ln f where every point weighs the same, with the parameters log₁₀ n, log₁₀ T and κ, using SciPy's `curve_fit` inside bounds.

The multi-population models are fitted in steps, so each population starts close to the right answer:

1. Seed the core from the slope of ln f against E over a low-energy window.
2. Fit the core alone on that window.
3. Subtract it. Fit the next population on the positive residual above its threshold, and so on.
4. Fit all populations together on every used point, starting from those values.

The windows and bounds with a noise floor, all on kinetic energy:

| Model | Population | Fitted on | T bounds | κ bounds |
|---|---|---|---|---|
| Maxwellian | single | all used points | 1 eV – 31.6 keV | |
| Kappa | single | all used points | 1 eV – 31.6 keV | 1.55 – 12 |
| Maxwellian + kappa | core | 20 – 700 eV | 1 eV – 1 keV | |
| | kappa | residual above 800 eV | 31.6 eV – 31.6 keV | 1.55 – 12 |
| 2 Maxwellians | core | below 400 eV | 1 eV – 3.16 keV | |
| | hot | residual above 300 eV | 31.6 eV – 31.6 keV | |
| 2 Maxwellians + kappa | core | 10 – 200 eV | 3.2 – 316 eV | |
| | warm | residual 200 – 1500 eV | 100 eV – 3.16 keV | |
| | kappa | residual above 1500 eV | 1 – 31.6 keV | 1.55 – 12 |

Densities are bounded to 10⁻³ – 10⁴ cm⁻³, and 10⁻⁴ – 10³ cm⁻³ for the kappa of the 2 Maxwellians + kappa.

With a fitted background there are no windows: T goes from 1 eV to 20 keV for every population, and κ from 1.55 to 12.

A fit is thrown away when:

- it has as many parameters as points, or more: it would go through them whatever they are;
- `curve_fit` does not converge;
- the second population ends above 20 keV;
- the density ends at its bound of 10⁴ cm⁻³;
- κ ends at 11.9 or more: it is stuck at its bound, so the population is really a Maxwellian.

## Goodness of fit and model choice

With a noise floor, each fit gets a reduced χ² computed in log space:

**χ² = Σ (ln f_obs − ln f_model)² / (N − p)**

where N is the number of used points and p the number of fitted parameters. With a fitted background, χ² is instead the average squared misfit in units of the expected one: about 1 for a good fit.

The **Model** choice, on each moment product and in the Inspector, decides which models are tried:

- **Auto (best χ²):** a core and a hotter population. With a noise floor it tries Maxwellian + kappa and 2 Maxwellians, and keeps the lowest χ². With a fitted background it tries one and two Maxwellians: they follow the spectra as well as a kappa, and their temperatures are fixed by the data. A third population is not tried: without it, 6 fits of 551 are lost on three flybys.
- **Any other choice:** fits that model only.

A record whose best χ² is above the limit is rejected. With a noise floor the limit is above **1**: real spectra fit at χ² ≈ 0.002 – 0.09, fits to pure noise around 3.7 – 4.4. With a fitted background it is above **16**, the same tolerance in its own units.

## The moments

From the accepted fit of each record:

- **density:** the sum of the densities of all the populations, n = Σ nᵢ;
- **T core:** the temperature of the coldest population. It stands for the temperature of the plasma;
- **T hot:** the temperature of the hotter population. With three populations it is the mean of the two hotter ones, weighted by their density. With a single one there is none.

They are published as the products `msa/moments_fit/<species>/density`, `T_c` and `T_hot`. Records without an accepted fit have no value. Until version 0.8 there was an effective temperature instead of T hot, the mean of all the populations. It was dropped: a small population with a badly known temperature decided it.

## Comparing the models

**MSA → Compare fit models**, in the toolbar or in the Tools menu, opens the energy flux of a species above one plot per moment (density, core and hot temperature). Each plot draws the six model choices, with the floor of 30 counts. A dot is a record with an accepted fit.

## Caching

The plugin fits whole UTC days. The result of each species, day, model and noise floor is cached for 30 days. The first plot of a day can take a minute; later plots and model switches back to an already fitted model are immediate.

## Reading the Inspector

- **Getting there:** the MSA menu, or a right-click on a panel, then *MSA → Inspect the fit at the middle of the panel*.
- **The line of text** under the slider gives the time of the record, the model kept, or why there is none.
- **Main plot:** the flux, or the phase-space density with the **Plot** choice. Filled points were used, hollow points are below the noise floor. The thick red line is the model, and the other coloured lines are its populations and its background. The grey line is the noise floor.
- **Lower plot:** the measured points divided by the model. A good fit leaves them scattered around 1, within their error bars. Points that stay on one side over many energies mean that the plasma does not have the shape of the model.
- **Table:** every model that converged for this record, best first, with its χ², moments and populations. Select a row to draw that model.
- **Only records with a fit:** the slider skips the records where no model converged.

The scales are the same for the whole day, so records can be compared.

## Error bars

χ² tells how well a model follows the points. The error bars tell how precisely the points fix each moment.

1. Each point has its own error: the random number of ions N, and the rounding of its square root on board. Together they are a relative error of 1.15/√N, so 115 % for one ion and 12 % for a hundred. The Inspector draws it on every point (SciQLop 0.15).
2. When the model misses the points by more than that, the errors are enlarged by the same amount.
3. These errors are carried through the fit to the density and the temperatures. On simulated spectra the bars agree with the spread of the fits.

Until version 0.8, one count was taken for one ion: the bars were up to 1.8 times too short.

The bars are one standard error, as a factor: 100 eV within a factor 2 means 50 to 200 eV. Beyond a factor **3** the Inspector says "not fixed by the data": the moment can be changed by that much and the fit stays as good. In the plots such a bar stops at a factor **10** each way.

What to expect:

- With a noise floor, T hot is often not fixed when the second population is a kappa. When κ is close to 1.5, most of the energy is in a tail beyond the last point. On 2024-09-04 this is the case of 301 of 445 fits, and of none of the 561 with a fitted background.
- T core is not fixed when the core is much weaker than the other population, or colder than the lowest points used.

What the bars do not include:

- The choice of the model. "Compare fit models" shows it.
- What a noise floor does to a faint spectrum, see *Which points a fit uses*.

## Limits to keep in mind

- The fit uses the energy spectrum only. It assumes an isotropic distribution and computes no bulk velocity.
- Heavies and Total mix ions of different masses, and no single mass converts their flux exactly. They are fitted as O⁺ and as protons respectively, so their moments are approximate; their product labels say so.
- One ion is worth the same flux for every species and energy, within 10 %; reading the L1 counts directly would be exact.
- On 2023-06-19 the H⁺ signal peaks at 11 eV during the whole day. The fitted background reports it as ions of about 4 eV. Whether they come from the spacecraft is not known.
- The windows above were tuned on flyby spectra. A very different plasma, much hotter or much colder, may need other windows.
