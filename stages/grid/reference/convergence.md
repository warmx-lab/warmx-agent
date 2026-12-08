# Resolved-scale convergence of a mesh

Recurring tasks: declaring whether a case's results are converged at resolved scales; registering a convergence
reading before its runs; checking a new case against a case class's record without new ensembles. The grid stage owns
the page because it fixes the mesh a statement concerns; [postprocess](../../postprocess/SKILL.md) forms the numbers.
Readings are recorded on issue #919 and on the issues of the case classes. No statement made under this page carries
a confidence level or interval: a difference between meshes is a numerical sensitivity, and the statistical factors
below only size a margin.

## 1. Definition

A **member** is one mesh at spacing h and step Δt, run as an ensemble of realizations (section 4). The mesh is
**resolved-scale converged** for a quantity Q over a layer and a time window when the ensemble mean of Q, formed only
from scales at or above the coarser member's cut in every direction (the **common band**: the amplitude or the
propagation cut of section 2, by the item's type), changes under refinement to (h/2, Δt/2) by at most a tolerance τ, its
estimation error included. Content the finer mesh resolves below the common band is not compared: more resolved
small-scale energy is no failure. Energy leaving the band for newly resolved scales is a resolved-scale change. Total
energy, the whole field and a rate are not required: the grid-scale filters move with the cell, and a purely numerical
large-eddy simulation has no PDE solution to converge to (Pope 2004). Once seeded realizations decorrelate, what can
converge is the distribution of Q over realizations, so ensemble means are compared. Classical convergence (observed
order, grid convergence index; Celik et al. 2008) remains the higher standard where a PDE target exists: analytic tests,
the viscous regime, a deterministic window read with three members.

## 2. Effective resolution and the two cuts

λ_eff,d is the shortest wavelength in direction d above which the coarser member's density-weighted energy spectrum,
divided by that of a member refined in d and smoothed by a three-bin running mean, stays within ε = 0.2 in ln of its
long-wave level (Skamarock 2004: where a spectrum begins to decay relative to a higher-resolution one). Origins, both
framework choices: ε = 0.2 in a quadratic quantity is an amplitude loss of about 10 % (a smaller ε narrows the band);
three bins is the smallest centred mean that suppresses the noise of one bin, at one bin of resolution in λ_eff.

A discretization keeps a wave's amplitude to shorter wavelengths than its propagation, so the page uses two cuts per
direction d, each defined by a criterion on a linear wave packet of the solver version:
- **Amplitude cut** λ_a,d = n_a,d Δ_d: the shortest wavelength whose packet loses at most ε/8 = 0.025 in ln of its
  energy per wavelength of travel (the continuous packet's travel over the same time). Origin: the ε above accumulated
  over a travel of eight wavelengths; eight is a framework choice, the transit of the wave-packet test, whose energy
  width equals the wavelength and which is read over eight widths (a larger number lowers the bar per wavelength and
  raises n_a,d). The loss accumulates with the travel: a wave that travels D at λ_a,d loses up to 0.025 D/λ in ln, D
  the continuous packet's travel over the time considered, so a statement about waves that travel farther than eight
  wavelengths states that loss, or reads the cut at the travel of its own waves. The loss of a wave by its arrival at
  a place D away is larger by the ratio of the continuous to the discrete group speed, over whose longer travel time
  it accumulates: at most 1/(1 − 0.05) at and above λ_p,d (the propagation cut), larger between λ_a,d and λ_p,d (at 8
  points per wavelength up to 1/(1 − 0.14) in z and 1/(1 − 0.28) in x, by the present values below). It is the
  analytic counterpart of λ_eff,d: the same ε on the same quadratic quantity, read on one wave against its conserved
  energy instead of on a spectrum against a refined member. The values reported for comparable cores are of this kind
  (about 7Δx for WRF, Skamarock 2004; about 8Δx for the IFS, Abdalla et al. 2013; 6-10Δx, Polichtchouk et al. 2023).
- **Propagation cut** λ_p,d = n_p,d Δ_d: the shortest wavelength whose packet's group speed over the test's transit is
  within 5 % of the continuous value. Origin: a framework choice, the 5 % of τ_arr (section 3): a wave at λ_p,d
  arrives at most 5 % of its travel time late against the continuous wave, over any transit; a smaller bar raises
  n_p,d.

Each criterion holds at its n and at every larger n of the test. **Measurement.** Once per solver version, with no
case run: both criteria at n points per wavelength on analytic tests (a viscous wave packet; DCMIP tests 2-1 and 2-2,
Ullrich et al. 2012; the linear mountain waves of #941) and the filters' transfer functions. Per case class the
deciding pair's spectra check n_a: where they measure a larger n in a layer, that value is used there.

**Present values**, what the present implementation delivers (wave-packet test, readings on issue #930; one linear
packet per direction, steepness 0.1, energy width equal to the wavelength, two-dimensional, isothermal, unsheared; z at
rest, group speed 1.38 m/s; x with a mean wind U = 20 m/s along the wave, U/c_g,x = 2.24 against the intrinsic group
speed, 28.9 m/s over the ground): n_a ≤ 6 in z and ≤ 8 in x for the dynamical core alone, 8 in z and ≤ 8 in x with the
scrub; 12 in z and 16 in x with the cleanse armed. The cleanse is armed by default (`i_cleanse` 1), so a default deck
carries n_a = 12 in z and 16 in x, and a statement from members that arm it cuts its amplitude-type items there. n_p =
16 in z and 24 in x for every filter configuration: the core's discrete dispersion sets it (at 8 points per wavelength
a packet travels 14 % slow in z and 28 % slow in x), and no filter changes it. The values belong to the test's
packets: a filter's loss per unit time becomes a loss per wavelength through the time the continuous packet takes to
travel one, which its group speed sets, and in x its wind ratio. y, x without a mean wind and x at another wind ratio
are not measured: a statement there uses the x values and says so. The analytic tests of #941 supersede these values
when they exist. A horizontal statement is conditional on n_a,x and n_p,x while x is unrefined.

**Cut.** The cut of an item, λ_c, is λ_a or λ_p of the coarser member, by the item's type (section 3); every rule and
statement names the cut it uses. Each band moment is also read at 2λ_c, one octave longer (the unit of the spectral
reading); where the class differs between the two readings, both are stated ("converged for λ ≥ 2λ_c; not converged
between λ_c and 2λ_c"). A cut below the pair's λ_eff is never read.

## 3. Diagnostics and the acceptance set

The families are Skamarock et al.'s (2019): kinetic-energy spectra, Richardson-number distributions, resolved
features. Fields ρ_b^½u′, ρ_b^½w′, ρ_b^½T′/T_b (ρ_b, T_b background density and temperature; primes, deviations).
**Band moments**: a two-dimensional discrete cosine transform (DCT) of each frame of the layer, a sharp cut at
λx ≥ λ_c,x and λz ≥ λ_c,z, the inverse transform, no taper. The **minimum set** of a layer and window has m = 15
items; a use adds items, never substitutes them. The set below is that of a forced wave case; another case class
(convective, shear instability) registers its own minimum set under the same rules before its first run: band
energies, the band fluxes its use depends on (a convective case the band buoyancy flux ρ_b⟨w′T′⟩, its seed scaled by
the convective velocity; Panosetti et al. 2019 for bulk convergence of convection), distributions and features.

| Item | Cut | Statistic | τ | Origin of the tolerance |
|---|---|---|---|---|
| Band energies E_u, E_w, E_T (3) | amplitude | D (section 6) | 0.10 | framework choice: 0.10 in ln of a quadratic quantity is about 5 % in amplitude per halving; a smaller τ needs larger ensembles (section 8). Where a use states an observation's uncertainty U, τ_use = U/3, which raises U by at most 5.4 % in quadrature |
| Band fluxes ρ_b⟨u′w′⟩, ⟨p′w′⟩ at the layer's bottom and top (4) | amplitude | D, in a slab λ_c,z thick | 0.10 | as above; the slab holds one cycle of the shortest in-band vertical wave, so its phase does not enter |
| Deposition profile G = −ρ_b⁻¹ dF_u/dz (1) | propagation | relative L2 over the layer's rows, G smoothed in z by a Gaussian of σ_z = (2 ln 2)^½ λ_c,z/(2π) ≈ 0.187 λ_c,z | 0.10 | as above; σ_z is derived: the smoother's amplitude response exp(−(2πσ_z/λ)²/2) is ½ at λ_c,z, so it cuts where the band does |
| Spectra in x and z (2) | amplitude | largest per-octave ln ratio of window-mean ensemble spectra | ε = 0.2 | the ε that defines the band: an in-band octave keeps the property that put it there |
| Distributions of Ri and of N²/N_b² (2) | amplitude | Kolmogorov-Smirnov (KS) distance, mean of per-frame values | 0.05 | framework choice: five points of cumulative probability, the 5 % scale of the other items |
| Resolved features: band centroids λx, λz (2) | propagation | relative difference of power-weighted centroids | 0.05, or one coarse spacing where larger | framework choice: 5 % in wavelength is 5 % in phase speed at fixed frequency; one coarse spacing is the coarser member's resolution |
| Arrival (1) | propagation | section 6 | τ_arr = 0.05 | framework choice: a delay relative to its transit is the relative group-speed difference; 5 % |

**Item type.** An item whose value at a fixed time and place depends on where a wave has travelled is
**propagation-type** and is cut at λ_p; one that depends only on how much variance or covariance a band holds is
**amplitude-type** and is cut at λ_a. A use's added items are typed by the same rule before the first run. Band
energies, spectra and the distributions of Ri and N²/N_b² pool a band's variance over the layer and window; the band
fluxes are a band's covariance through a level, read in a slab one λ_a,z thick so the phase does not enter; a delay
moves these window items by at most τ/4 where they are decided (stationarity, section 6). The deposition profile
places the band's flux divergence at the heights the waves reach before they dissipate; the centroids test the
dispersion relation (5 % in wavelength is 5 % in phase speed at fixed frequency); arrival is a time of travel. In a
forced, steady case a band energy inherits the propagation error through E = F/c_g, so an amplitude-type item at
scales between λ_a and λ_p is stated with that caveat.

**Spectra**: detrended, a fixed Tukey taper of parameter 0.2, a DCT (detrending and the DCT have little impact:
Blazica et al. 2015). An octave is admitted only where the analysis length holds four wavelengths of its longest
member (x: the analysis core; z: the layer, else a column centred on it spanning four of the longest in-band
wavelengths, clipped at the ground and stated); with fewer cycles the taper sets the estimate (framework choice,
trading the longest admitted octave against taper spread). The spread between two registered tapers on the deciding
octave is added to e outside the ensemble factor: it does not shrink with n.

**Informativeness.** KS of Ri is read only where the member's distance from the background-only field is at least
3 × 0.05, so a change at the tolerance is at most a third of the wave signal (framework choice: a smaller factor
admits a nearly blind test, a larger one excludes the onset of breaking). KS of N²/N_b² (N buoyancy frequency) is read
only where its interquartile range in the finer ensemble exceeds 0.5, stratification perturbed by half its background
(framework choice: a smaller value admits a distribution the wave barely perturbs, a larger one excludes waves short
of overturning). An item failing either test is **NOT APPLICABLE**: reported, outside the layer's class; m stays.

**Reported, not decided:** unstable fractions; the breaking altitude (lowest height where the band unstable fraction
exceeds 0.01, framework choice: a smaller threshold follows a few unstable cells, a larger one places
breaking above its onset); Λ(z), the filters' share of the dissipation; λz,min(z) = 2π[2Hν/(kN)]^¼, the shortest
vertical wavelength molecular viscosity ν leaves (H scale height, k horizontal wavenumber; Vadas 2007); σ_c/σ_f. A
quantity that depends on the dissipation mechanism (heating, mixing, secondary waves) is NOT ASSESSED where Λ > 0.5,
the filters then carrying most of the dissipation. Λ counts the filters only: an explicit closure's share is modelled
physics and enters the closure-sensitivity label (section 7), never this rule. A total that passes while its band
moment fails reads NOT CONVERGED AT RESOLVED SCALES ("flux moves to newly resolved scales"), with the finer member's
band fraction.

**Event totals:** over forcing onset to the run's end T_end, the time integrals of the four bound fluxes and the
deposited momentum ∫(F_u,bot − F_u,top) dt; m = 5. They are amplitude-type: how much the band carried, the end leak
(section 6) bounding what a delay moves.

## 4. Members and realizations

**The deciding pair** refines every discretization length the production member's accuracy depends on in the refined
direction, with the step in proportion, (h, Δt) → (h/2, Δt/2): the claim concerns the discretization a user runs
(systematic refinement, Celik et al. 2008). A member refined in h at an unchanged step is an **attribution member**,
read by the half-step gate (section 9); a family registered at a fixed step decides only after its finer member's
half-step gate passes, else its statements read "rows at fixed step".

**Ensembles.** Each member is an ensemble of n realizations of one mesh that differ only by **the seed**, at one
registered step no realization reduces (one whose step departs is reported, its later spread an upper value). The seed
has a stated form and a velocity amplitude stated as a fraction of the forcing's, at least the difference between the
pair's members at the seeding time, so realizations decorrelate before the decided windows; the seeded ensemble mean
differs from an unseeded realization by at most e, else the member's items are NOT ASSESSED. **No spread is borrowed**
from another mesh, a member without its own ensemble is not in a deciding pair, and the pair's own difference never
enters σ: it is signal.

**Layers above the refined rows.** Where both members share the rows of a layer, a difference there is inherited:
"the sensitivity of [layer] to the rows below z_r is D", in the classes of section 7. The convergence of those rows is
NOT ASSESSED, naming the deciding member (those rows halved) and its cost.

## 5. Regimes

Per item, layer and window, from each mesh's own realizations. **A quarter of the tolerance** bounds each effect other
than the discretization change separately (regime, delay, gates, dynamic refinement; framework choice used
throughout); these bounds are not subtracted from τ.

- **Deterministic**: on both meshes every frame's realization difference, divided by the magnitude of the window
  statistic (not the frame value, which can cross zero), is at most τ/4. D is the larger of the window value and the
  largest difference of block means, blocks of T_b = 4Δs/τ_arr (Δs the output interval), each divided by the finer
  ensemble's window statistic. T_b is the shortest transit at which arrival applies, so a displacement arrival cannot
  resolve is not counted as amplitude. Every block counts; the per-frame rms is reported.
- **Transitional**: not deterministic, and g > 2, g the rms of the realization difference over the window's last third
  divided by that over its first third (framework choice: a doubling within the window makes a window-averaged spread
  wrong at either end by more than √2). D from window means; σ the deterministic upper value; ν = n_c + n_f − 2.
- **Statistical**: not deterministic, g ≤ 2. D from window means; σ and e from section 6.
- **Viscous**: deterministic, λ_p,z ≤ λz,min/2 (the propagation cut, as the whole field, phases included, is
  compared; one octave of margin, framework choice) with λz,min at the largest k
  carrying at least 1 − τ of the band flux, and Λ ≤ τ/4 (a grid-tied share Λ of the dissipation moves a deposited
  quantity by at most about Λ in ln, held to the quarter bound). The whole field is compared; an error estimate needs
  three members and the transmission F(z_t)/F(z_b) per horizontal-wavenumber band.

## 6. Statistics and estimators

**Metric.** D = |ln Q̄_c/Q̄_f| of the ensemble means (c coarser, f finer) where every realization keeps one sign over
the window, else |Q̄_c − Q̄_f|/max(|Q̄_c|, |Q̄_f|); relative L2 for profiles; the window statistic is the trapezoid
mean.

**Spread σ**, per mesh; pooled σ = ((σ_c² + σ_f²)/2)^½. Deterministic and transitional: the largest rms over the
window's thirds of the per-frame difference of two realizations, divided by √2 (no averaging credited). Statistical:
σ_ens, the standard deviation of the window statistic over the ensemble (ν_ens = n_c + n_f − 2), and σ_ts =
sd(d)/(2 n_eff)^½ from the per-frame difference d of two realizations, n_eff = T/(2τ_dec) (the variance of the mean of
an exponentially correlated series over T is 2τ_dec s²/T), τ_dec the lag where the autocorrelation of d first falls
below 1/e (linear between lags), ν_ts = min(n_eff,c, n_eff,f) − 1. An n_eff estimated from the series is uncertain
(Zwiers and von Storch 1995); σ_ens guards against it.

**Estimation error.** e = max_i t_(0.975, ν_i) σ_i (1/n_c + 1/n_f)^½ over the regime's estimators, plus each registered
estimator spread (taper; the deposition smoother against a second registered implementation of the same kernel) added
outside the ensemble factor. e_m is e with every t_(0.975, ν_i) replaced by t_(1 − 0.025/m, ν_i), the added
estimator spreads unchanged, so e_m ≥ e; m the registered set size (a Bonferroni division for a union of m readings,
conservative for correlated readings; Wilks 2016 on simultaneous tests). The 0.975 quantile is the conventional
two-sided 5 % point used as a sizing constant. A gate member (one realization) is read against the production
ensemble of n: the factor is (1 + 1/n)^½, σ that ensemble's; no class is formed from single members.

**Items without a moment.** For the spectra, KS and centroid items, σ is the spread of the item's statistic between
two realizations of one mesh, formed as the statistic itself (the largest over pairs where n > 2), with the regime's
factor and ν; the spectra item's maximum over octaves is one reading, its octaves counted once in m (framework choice:
the octaves of one spectrum are not independent). Where a regime takes a realization difference and n > 2, it is the
largest over pairs. The deterministic regime uses ν = n_c + n_f − 2, as the transitional.

**Stationarity.** γ, the least-squares ln-rate of the ensemble-mean band envelope over the window, per mesh. Window
items are decided only where 2 max(|γ_c|, |γ_f|) δ_L ≤ τ/4, the change a delay can make in a quadratic quantity;
δ_L is the measured delay of layer L's crossing (the larger arrival reading, from forcing onset) plus the larger
realization-pair reading and Δs/2, else τ_arr times L's crossing time. Elsewhere window items are NOT ASSESSED.
**Event totals** need no stationarity: they are decided where the end leak δ_L |F̄_f(T_end)|/|∫F̄_f dt| ≤ τ/4 (the
finer ensemble's flux over the last T_b: the part of the integral a delay moves past the end), σ from the
realizations' integrals, ν = n_c + n_f − 2.

**Arrival.** A member crosses a level where its band envelope first reaches 0.5 of its level value on the rise before
it, ln-linear between frames; Δt_own compares each member against its own level, Δt_com both against the finer member's.
The lowest decided layer is read from forcing onset (its transit), every other from the lowest layer's crossing.
Applicable where the transit is at least 4Δs/τ_arr (Δs at most a quarter of the admitted delay). D = max(|Δt_own|,
|Δt_com|)/transit; e = [(t σ_twin)² + (Δs/2)²]^½/transit, σ_twin the readings' spread between realizations, t =
t_(0.975, n_c + n_f − 2) (t_(1 − 0.025/m, n_c + n_f − 2) in e_m). NOT CONVERGED needs both readings beyond τ_arr + e_m
with one sign; otherwise section 7 applies with τ_arr. No amplitude difference counts as timing, nor the reverse.

## 7. Classes, precedence and reporting labels

An item is classed only when its own preconditions hold: its ensembles, stationarity (window items), the end leak
(event totals). Otherwise it is NOT ASSESSED. An item outside its domain (an octave short of four wavelengths, an
uninformative distribution, arrival where the transit is shorter than 4Δs/τ_arr or the case has no forcing onset) is
NOT APPLICABLE (section 3): a property of the case, not a missing reading.

| Class | Condition | Sentence it licenses |
|---|---|---|
| RESOLVED-SCALE CONVERGED | D + e ≤ τ | "In [direction] at [spacing, step], the ensemble mean of [Q] over [layer], [window], from scales ≥ [λ_c,x, λ_c,z] (the [amplitude / propagation] cut), changes by [D] under refinement to [h/2, Δt/2], within τ = [τ] including its estimation error [e] (n = [n] per mesh; [one pair / with 2h]); scales present only on the finer mesh are excluded. A single run determines [Q] only to about [σ]." |
| NOT CONVERGED AT RESOLVED SCALES | D − e_m > τ | "[Q] over [layer], [window] changes by [D] at scales both meshes resolve, more than τ + e_m = [ ]; limiting item [ ], margin [D − e_m − τ]; the change [originates in the layer / is inherited from below]; attribution member [ ]; gates [read / unread]." |
| AT THE TOLERANCE | neither, at the cap n_max | "[Q] over [layer], [window] changes by [D] with estimation error [e] (n = [n_max] per mesh): D + e exceeds τ and D − e_m does not, so [Q] reads converged at τ* = [D + e], not at τ = [τ]. A single run determines [Q] only to about [σ]." |
| NOT ASSESSED | a precondition missing | "[Q] over [layer] is not assessed: [precondition]; the deciding reading is [run, cost]." |

Below n_max an item meeting neither inequality is **undecided**, and the ensemble grows at the registered look. The
classes are disjoint (D + e ≤ τ and D − e_m > τ exclude each other, as e_m ≥ e ≥ 0). There is no class "within
intrinsic variability": where σ > τ the class is stated with σ beside it. **Oscillation**: where a 2h member exists, a
pass of (h, h/2) also needs the 2h → h difference to be at least the h → h/2 difference with the same sign, block by
block or on ensemble window means; otherwise NOT ASSESSED (oscillatory convergence, Celik et al. 2008).

**The layer's class**, in this order:
1. NOT CONVERGED AT RESOLVED SCALES when any item reads it (a union of m readings, hence e_m);
2. else NOT ASSESSED when any item is, or a gate (section 9) is unread or moves an item by more than τ/4;
3. else undecided below n_max, or AT THE TOLERANCE at n_max when any item reads it;
4. else RESOLVED-SCALE CONVERGED: every item converges (an intersection, which needs no adjustment).

**Precedence and its reason.** A missing precondition of the layer (an unread or failed gate, another item not assessed)
never masks an item that reads NOT CONVERGED. That item's own preconditions hold, so its change beyond τ + e_m is a
property of the configuration a user runs; a gate shows only that a converged reading is no artefact of an error both
meshes share, so an unread gate can only withhold a positive statement. The sentence names the unread gates, and the
origin stays unattributed until they are read. Each window has its statement; a NOT CONVERGED window is never pooled
with others. Each reading, at λ_c and at 2λ_c, is classed separately over the m items, every item at the cut of its type
(section 3), and its statements name each item's cut (section 2). NOT APPLICABLE items do not enter the order.

**Reporting labels.** Every reported result carries label 1, and labels 2 and 3 where they apply; the labels are never
merged (decision and evidence: #992).
1. **Numerical uncertainty**: the result's class, Λ(z) (section 3) and e (section 6; with two realizations, the twin
   floor, the difference between two realizations of one member). "Not assessed" belongs to this label only.
2. **Closure sensitivity**: a result in or above a layer where an explicit subgrid closure engages (a nonzero closure
   coefficient in a cell of the layer within the result's window) states its range over the closure's constant c, from
   members differing only in c, read against the twin floor e_c of the test of (b). Engagement is a local state, never
   an altitude: N² < 0 for the overturning closure (`overturning_mixing.f ov_k_form()`); Ri_g below `ri_smag` with a
   positive Lilly magnitude for the Smagorinsky-Lilly closure (`smagorinsky_model.f`); a nonzero eddy coefficient for
   the dynamic model (`n_les` 2) and the prognostic TKE closure (`n_les` 3). Until measured the result reads "closure
   sensitivity not yet measured" and is reported.
3. **Structural limit**: a mechanism the geometry cannot represent, stated once per case (two-dimensional slabs,
   section 10).

**Withholding.** A result is withheld only if (a) the state is outside a physical bound stated with its origin before
the run is read (in the registration or [check-run](../../check-run/SKILL.md)), or (b) the test below shows it set by
the constant and not by the flow. An engaged closure, a sensitive result and a change against a closure-free member
withhold nothing.

**Test of (b)**, per item, layer and window. Members at c₀ (the production value), c₀/1.5 and 1.5c₀, and a twin (a
second realization) at c₀; Q(c) the window statistic; a = |Q_twin − Q(c₀)| and e_c = |ln Q_twin/Q(c₀)| (the twin
floor of the closure members); p = ln[Q(1.5c₀)/Q(c₀/1.5)]/ln 2.25, with one-sided p₋ and p₊ per step. Q is **set by
the constant** only if all hold: (1) the twin and both neighbours are in ln form (section 6), the three Q of one sign,
each |Q| > a; (2) p₋ and p₊ of one sign, neither zero; (3) each step's |ln ratio| > e_c; (4) |p| − e_c/ln 2.25 ≥ 1.
Otherwise it reads "(b) not shown: condition [k]"; without both neighbours over the twin's frames, "(b) not formed:
[reason]". A withheld result reports p and Q at each c as the dependence; the value at c₀ is not reported as a result.
A quantity with no window statistic is not tested. *Origin:* at a fixed state K ∝ c² (the overturning and
Smagorinsky-Lilly forms); for Q = Q_flow + B cⁿ with |n| ≤ 2 (a response at most linear in K), p is the mean over ln c
of n f, f the closure part's share of Q, so |p| ≥ 1 means a mean share of at least one half; e_c/ln 2.25 carries the
floor into p, so the dependence is shown, not inferred. The test applies to a closure with K ∝ c² at a fixed state; for
another dependence of K on c (the prognostic TKE closure, whose coefficient is a cube root of a product of constants,
or the dynamic model, which has no fixed constant) the threshold is re-derived from that dependence and registered
before the members are read. *Not decided:* which c is right, or accuracy. *Limits:* the floor is measured at c₀ only;
a response steeper than linear in K (|n| > 2) passes with f ≥ 1/|n|; opposite-signed parts make f a share of a reduced
net value; p = 1 exactly stays "not shown" wherever e_c > 0.

## 8. Ensemble size and looks

The registration fixes the first-look size n_0, the cap n_max (set by cost) and at most two looks with the same factors
(framework choice: each look is another chance to cross a bound, so their number is fixed and small); an item decided at
the first look stays decided. From a pilot of two realizations per mesh, the planning size is the smallest n with
t_(0.975, 2n−2) σ (2/n)^½ ≤ τ − D − s_add (to converge; s_add the registered taper and smoother spreads) or
t_(1−0.025/m, 2n−2) σ (2/n)^½ < D − τ (not to). A pilot σ with two degrees of freedom can be about 6.3 times too small
(the 0.025 quantile of χ²₂ gives a variance factor of 39.5), so the size is re-estimated at the first look; members are
added in equal numbers per mesh, and the second look is at n_max. With n = 2 and m = 15, t_(1−0.025/15, 2) ≈ 17: two
realizations per mesh rarely decide NOT CONVERGED.

## 9. Gates

Once per case class and solver version, in the deterministic window on the production member's rows, each against the
production ensemble: half step (attribution), Krylov tolerance ÷ 10, filter dose × 2, boundaries (lateral domain and top
sponge each moved by a quarter of their depth). The perturbation sizes are framework choices: large enough that a τ/4
sensitivity shows above e, small enough to keep the regime. Each gate moves every item by at most τ/4 (D + e), so the
four in quadrature stay within τ/2; each item is read at the cut of its type, except under the dose. The filter-dose
gate is amplitude-type: it asks how much a band keeps under twice the dose (a filter moves the group speed only below
λ_p, where the core's group speed already departs, section 2), so every item it reads is formed at λ_a, its two members
sharing one mesh and its dispersion. The dose member is continued through the statistical windows and read there as an
item. A gate passed in the deterministic window does not show that its parameter leaves a saturated window unchanged;
that limit is stated with every gate but the dose.

## 10. Further rules

- **Terrain** is filtered at λ_a,x, so the forcing puts no energy where the mesh damps; terrain drag is classed only
  when evaluated at the surface with its budget against the band flux at the lowest clear level closed within τ.
- **An unrefined direction** is named in every statement ("in z at dx [Δx]"); a direction decided by the case class's
  pair names that record ("in x by the case-class pair [record]; in z by this pair").
- **Dynamic refinement** is accepted when band quantities move by at most τ/4 and neither cut grows: n_a and n_p,
  measured with the refinement armed, are at most the values of section 2.
- **A filter change** (its detector, rate or dose rule) is a new solver version, accepted by convergence under the
  changed filter, every bound below absolute and registered before its runs: (1) the analytic tests of section 2 give
  with it n_a at most 8 in each direction and n_p at most 16 in z and 24 in x, the values measured for the dynamical
  core with the scrub (the core alone reads n_a ≤ 6 in z); a filter that damps without changing the group speed leaves
  n_p at the core's value and is decided by n_a; (2) for each case class read under the change, the coarser member
  against the finer member, both with the changed filter and with ensembles registered by section 8 (an item undecided
  at n_0 is grown to n_max, never read as a pass), reads no item NOT CONVERGED AT RESOLVED SCALES (section 7), each item
  at its cut, and the pair's spectral λ_eff,d/Δ_d is at most the changed filter's measured n_a of (1); (3) its
  filter-dose gate (section 9, at λ_a) moves no item by more than τ/4 (D + e). The statement names n per mesh and,
  with n = 2, that the pair rarely decides NOT CONVERGED (section 8). The difference from the form it replaces, n_a
  and n_p included, is reported, never decisive: where the filters carry a share Λ (section 3) well above τ/4, a
  change of the delivered dose can move band items near λ_a by up to about Λ in ln, so that difference reads the
  case's dependence on the filters as well as the change. The cleanse armed by default is the present filter, not a
  change under this rule: it delivers n_a = 12 in z and 16 in x (section 2), and a statement made with it armed uses
  those cuts.
- **Two-dimensional slabs** have no third dimension: no vortex stretching, an inverse energy cascade, and no transverse
  breakdown of an overturn or a shear instability; where armed, the overturning closure stands in for the breakdown of
  an overturn. Their results carry the structural label: quantities that depend on the breakdown or on the direction of
  the cascade (for example the mixing efficiency, the heating profile, the secondary waves and the spectrum below the
  overturn depth) are labelled as from a two-dimensional surrogate; every other item is reported with label 1, and
  label 2 where a closure engages (section 7).

## 11. Procedure and registration

**Once per solver version**, and after a scheme or filter change: the analytic tests (section 2), which give n_a and
n_p per direction and filter configuration; a filter change is then accepted under section 10.

**Once per case class:** the gates; the deciding z pair and the x pair with their ensembles (the coarser ensembles may
be shared where the decks are identical); the pair refining the rows above the z pair's refined rows; where affordable
a three-member check (2h, h, h/2) in the deterministic window, which tells whether differences are in the asymptotic
range. The class record, on its issue, holds per layer the classes, σ, the regime and the ranges of the admission
quantities over its ensembles.

A **case class** is fixed by its forcing type and the registered ranges of the admission quantities; its **pilot
family** is the deciding pair with its ensembles and gates. Where no class record exists, every statement is NOT
ASSESSED, naming the class registration and its cost. The estimators are owed as code (#919); until they exist no
class is read.

**Per new case, without a new ensemble**, at the class's coarser-member mesh and step only: (1) declare quantities (the
minimum set and the use's) on the record's layers and windows, and τ; (2) read on the production run the admission
quantities: terrain spectrum against λ_a,x, critical levels, λz,min against λ_p,z (section 5), the band fraction (read
against the record's coarser-member range; the record's finer member holds at least 1 − τ, so the excluded part is
within the tolerance), Λ(z) and unstable fractions; (3) within the class's registered ranges the case inherits the class
statement, naming the record; otherwise it is NOT ASSESSED, naming the deciding pilot family (at most one per case
class) and its cost.

**Registered before the first run:** quantities, layers, windows, τ; the type of each item (section 3), λ_a and λ_p
per direction and the source of n_a and n_p; the cut every rule reads at (section 9's dose gate at λ_a); the seed
(form, location, fraction) and the unseeded realization; n_0, n_max, the looks, m; Δs; the pair, attribution members
and gates; the estimators in code, tested on synthetic inputs of known answer; the second smoother and the two tapers;
the labels each item will carry (section 7), the closure members (c₀/1.5, 1.5c₀ and a twin of c₀) or "closure
sensitivity not yet measured", and each physical bound of condition (a) with its origin. A rule written after the data
were seen makes the reading exploratory: labelled so, it decides nothing.

## 12. What the framework does not establish

- Accuracy: self-convergence is not accuracy (Jablonowski and Williamson 2006); breaking mountain waves are of low
  predictability, models differing more than one model's sensitivities (Doyle et al. 2011).
- The whole field, total energy or a rate outside the viscous regime; rows neither member refines (a sensitivity); a
  direction never refined (conditional on the solver version's n_a and n_p); content longer than the analysis length
  admits.
- That differences shrink under further refinement ("increasingly insensitive"): one pair shows a change within τ;
  only the three-member check (section 11) shows the trend.
- The distribution of σ itself: more members are needed for variability than for a forced response (Milinski et al.
  2020).
- The cuts as scheme properties outside the scope of their measurement (section 2): another wave, amplitude, shear or
  background, another group speed, y, x without a mean wind or at another wind ratio, a travel beyond eight
  wavelengths.
- The right value of a closure constant: the closure members measure dependence only; a result for which (b) is not
  shown is not thereby set by the flow, nor accurate.
- In a two-dimensional slab, the three-dimensional breakdown the closure stands in for.
- A consistent limit: a z pair at fixed dx converges at best to that dx's limit, a shorter horizontal wavelength
  needing a shorter vertical one (Polichtchouk et al. 2019).

## Sources

F: full text read; A: abstract only, cited for its abstract-level claim alone. Abdalla et al. 2013 (F): IFS effective
resolution near 8Δx. Blazica et al. 2015 (F): detrending and DCT in spectra. Celik et al. 2008 (F): systematic
refinement, observed order, grid convergence index, oscillatory convergence. Doyle et al. 2011, Mon. Wea. Rev. 139 (A):
low predictability of breaking across models. Jablonowski and Williamson 2006 (F): a model as its own reference.
Milinski et al. 2020, Earth Syst. Dynam. 11 (A): ensemble size for variability. Panosetti et al. 2019 (A): bulk
convergence of convection-resolving simulations. Polichtchouk et al. 2019 (F): horizontal and vertical wavelengths
refine together; 2023 (F): 6-10Δx. Pope 2004 (F): grid-tied filters, no PDE limit for numerical large-eddy simulation.
Skamarock 2004, Mon. Wea. Rev. 132, 3019-3032 (F): kinetic-energy spectra, effective resolution, about 7Δx for WRF.
Skamarock et al. 2019, Mon. Wea. Rev. 147, 2641-2656 (A): spectra, Richardson-number distributions and resolved features
as resolution measures. Ullrich et al. 2012 (F): DCMIP tests. Vadas 2007 (F): λz,min. Wilks 2016, Bull. Amer. Meteor.
Soc. 97 (A): simultaneous tests (it recommends false-discovery-rate control; the page's Bonferroni division is the
conservative choice for a small fixed m). Zwiers and von Storch 1995, J. Climate 8, 336-351 (A): tests with an estimated
effective sample size.
