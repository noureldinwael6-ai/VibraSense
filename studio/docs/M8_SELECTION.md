# Choosing an analysis method · M8.4C

Run **Start VibraSense Dev.bat** and choose **Inspect signal quality** in a recording review or replay. For an already exported interrupted prefix, use **Inspect latest interrupted prefix**. **Quick magnetic analysis** shows the selected diagnostic and why it was chosen. If no single method is defensible, open [What can be recovered?](M8_RECOVERY.md) for the local observations.

Switch to **Advanced** before opening the review. Expand **Compare methods and assumptions** to see the coordinate, clock, comparison rows, candidates and reasons. **Refine** tests the proposed magnetic model when available. For eligible ruler motion it also compares linear and quadratic drag. A rejected magnetic fit stays in the comparison and the quick result remains selected. **Refresh signal quality** returns to the quick view. Download the ZIP to retain the review and its evidence.

## Peak and zero-crossing timing · M8.5B

In **Advanced**, open **Inspect signal quality** and expand **Compare methods and assumptions**. The comparison appears with the quick review and stays the same after refinement. To try it without a device, replay **Synthetic · MathLab case 11001** under **Experiments & exports**. A water export illustrates why the comparison needs a resolved equilibrium. Its median cannot define a physical zero.

The comparison follows the selected signed magnetic coordinate, either a weighted projection or a supported three-reference curve. Simulations use their own simulated references. Each stretch needs six alternating turns, with at least eight sample spacings per cycle using the largest local spacing. A repair, unavailable row, stage change or clock break separates stretches. The displayed row numbers are inclusive. Timestamps are microseconds on the source clock.

| Timing | Calculation | Sensitivity shown in Hz |
| --- | --- | --- |
| Peaks and troughs | Measure from each observed peak to the next peak and from each trough to the next trough. | Allow one largest local tick interval on either side of each turn. |
| Zero crossings | Within each half-swing interpolate between the two observations straddling equilibrium using their actual timestamps. A single exact zero uses its own timestamp. Measure rising to rising and falling to falling. | Use the bracketing samples that clear one noise scale on each side of zero. |

Each frequency is the reciprocal of its own median full-cycle period. Sensitivity spans the lowest and highest frequencies possible under the stated timing adjustments across the observed cycles. These overlapping cycles are dependent. The ranges carry no confidence level. The separate M2 comparison uses a smoothed, uniformly spaced grid and rising crossings only.

Both turns must clear equilibrium on opposite sides by at least four local noise scales. Repeated crossings and zero plateaus split off ambiguous swings. A frequency difference over 10%, a local period deviation over 12% from its median, or a spread over 10% of the median period across stretches flags a conflict. Existing method-selection conflicts are retained. The comparison never pools stretches, overrides a selected method or estimates mechanical damping or viscosity.

The preview shows up to twelve stretches and the first crossing of each successful comparison. In the downloaded `manifest.json`, `turn_timing.runs` contains the full turn rows and ticks, reasons, period ranges and crossing events. Each event records direction, bracketing rows, interpolated time in microseconds and the rows used for sensitivity. Equal bracketing rows indicate a single exact zero. Manifest stops are exclusive.

## Frequency-domain comparison · M8.5B

In **Advanced**, open **Inspect signal quality** and expand **Compare methods and assumptions**. Look below the turn and zero-crossing results. The spectral comparison stays visible after **Refine**. In **Experiments & exports**, replay the archived water recording `water_batch1_fault` to see the spectrum. Its missing reference pair prevents a signed loss comparison. Synthetic MathLab case 11001 has observed turns but too few cycles for a repeatable peak in both halves.

**Read the plot.** The solid line shows magnetic spectral power near the peak. The dashed line shows a steady sinusoid fitted at the same frequency on the same timestamps. Both use the same finite Hann window and each is divided by its own peak power. The middle horizontal line marks half power. A short observation broadens even a steady tone. Zero padding by eight helps locate the half-power crossings between bins. The native bin spacing remains the sampling frequency divided by the original observation count. Neither the plotted width nor the difference between widths supplies a damping rate.

**Check support.** Match the turn and crossing rows exactly, keeping stretches separate. Reuse the method selector's split check for identical rows. Without a usable timing match the selector's uninterrupted interval may still support a frequency. If the selector stops early on conflicting rhythms, a continuous block can expose competing peaks. Only a matched signed interval can supply the magnetic loss comparison. No spectral result changes the selected method or supplies mechanical damping or viscosity.

- Require 96 to 4,096 retained, reliable rows in one stage and clock segment. Exclude repairs, missing values, step deviations over 5% and cumulative clock deviations above a quarter tick. Each half must resolve variation at least twice the projected noise. No samples are interpolated.
- Remove the Hann-weighted mean. Check the full record and both halves for a peak at bin three or higher with at least 45% of non-DC power in the peak and its two neighbors. Require at least eight samples per cycle using the largest spacing. This screen cannot rule out aliasing.
- Compare the interpolated spectral frequency with observed timing. A difference above 10%, inconsistent half peaks or a second maximum at least two native bins away with at least 25% of the main peak power flags disagreement. The frequency sensitivity is the larger of half a native bin and the spread of full and half frequencies. The separate M2 result uses its own smoothed grid and eligibility rules.

**Read the magnetic loss.** Project each equal-length half onto sine, cosine and a constant with Hann weights at the full-record frequency. An odd central row stays in the full spectrum and is omitted from the amplitude pair. Divide the log early-to-late amplitude ratio by the time between the weighted window centers. Each amplitude must reach four projected noise scales. Require at least 15% loss and a drop exceeding two noise scales. Vary the two amplitudes in opposite directions by one noise scale for sensitivity at fixed frequency. Neither sensitivity range has a statistical confidence level.

Check the resulting decaying sinusoid by direct least squares on actual timestamps. The residual RMS relative to signal span must stay within twice the noise fraction, with a 2.5% floor and 18% ceiling. Compare the robust envelope only on matching rows. Rates differing by over 30% of their median flag conflict. A poor fit can leave a frequency available while withholding loss.

The preview shows up to twelve stretches. The ZIP manifest keeps `frequency_domain.runs` with zero-based row bounds, exclusive stop, source ticks, sampling checks and a `timing_run` index when matched. For evaluated spectra, `power_fraction` starts with native bin one, excludes DC and sums to one. `profile` stores the local plotted curves with their first frequency and step. `loss.halves` records the original row ranges, center times relative to the first tick and amplitudes in the selected signed magnetic coordinate.

## Magnetic logarithmic decrement · M8.5B

In **Advanced**, open **Inspect signal quality** and expand **Compare methods and assumptions**. Look for **Magnetic logarithmic decrement** below the timing comparison. Replay **Synthetic · MathLab case 11001** for an offline example.

Read peaks and troughs separately. Each amplitude is the absolute distance from equilibrium in the selected signed magnetic coordinate. A consecutive pair of peaks or a consecutive pair of troughs spans one full cycle. For amplitudes `A` and `B`, the dimensionless decrement is `δ = ln(A / B)`. A positive value indicates a smaller second amplitude. An individual cycle can show growth even when the entire stretch decays.

For `n` cycles the displayed decrement is the mean of their log ratios, `ln(first / last) / n`. The magnetic loss rate divides the total log loss by the actual elapsed seconds between the first and last like turns. The rate is in 1/s. These magnetic results cannot establish a mechanical damping coefficient, damping ratio or viscosity.

- **Cycle range** shows the smallest and largest individual decrements. **Noise sensitivity** lowers the first amplitude and raises the last by one local noise scale, then reverses those changes. It describes sensitivity to endpoint amplitudes and carries no statistical confidence level.
- Each stretch needs consistent timing and at least six consecutive alternating turns at least ten noise scales from equilibrium. The first weak turn ends the supported prefix. If later motion exceeds the larger of the preceding two amplitudes by over 30%, the prefix is withheld too. No cycle crosses a repair, timing break or stage boundary.
- Each direction needs at least 15% total loss that stays positive under the noise check. Growth or a rebound over 15% between like turns can prevent an estimate. A conflict is shown when only one direction qualifies, when timing disagrees, or when the spread between directions or comparable stretches exceeds 30% of their median decrement. No common value is fitted.

The screen shows up to twelve stretches. The ZIP manifest stores every stretch under `log_decrement.runs`. Each `timing_run` points to the corresponding zero-based entry in `turn_timing.runs`. Supported directions include `pairs` with row numbers, original timestamps in microseconds, amplitudes, elapsed seconds, decrement and magnetic rate. The check leaves the selected analysis and physical eligibility unchanged.

## Robust magnetic envelope · M8.5B

In **Advanced**, replay **Synthetic · MathLab case 11001**, open **Inspect signal quality** and expand **Compare methods and assumptions**. Find **Robust magnetic envelope** below the decrement. The median rate summarizes magnetic loss in inverse seconds. A large residual can indicate changing decay or a disturbed turn. Compare the ordinary loss rate and the two directions above before interpreting a stretch. The comparison remains visible after **Refine** and never selects a model or establishes mechanical damping or viscosity.

The method uses only stretches with consistent peak and crossing timing. For each adjacent pair of observed turns, the half-swing amplitude is half the absolute difference between their signed coordinates. Its time is the midpoint of their actual timestamps. The first weak half-swing ends the fit. Require at least five consecutive amplitudes of ten noise scales or more. Withhold a prefix if motion later exceeds the last supported amplitude by over 30%.

For two half-swings with amplitudes `A` and `B` separated by `Δt` seconds, the loss rate is `ln(A / B) / Δt`. The Theil–Sen estimate is the median of those pair rates. This direct calculation has no iterative convergence test. It uses all pairs up to 128 half-swings. For longer stretches it uses 128 evenly spaced indices including both ends, with at most 8,128 pairs. All supported half-swings contribute to the median log intercept and residuals. Elapsed seconds start at the first midpoint.

The sensitivity range takes the median of the pairwise lower limits and the median of the upper limits. For each pair the lower limit uses `A − σ` and `B + σ`. The upper limit reverses those shifts. This varies each amplitude within one projected noise scale with the clock and support fixed. Pairs share observations. The range has no confidence level and excludes timing, calibration and model uncertainty.

The following screens are diagnostic choices for this comparison.

- Require at least 15% observed and fitted loss, positive lower sensitivity and no final rebound above 15%.
- The median absolute log residual may be at most 10% of the fitted log loss. Mark residual magnitudes above `ln(1.15)` as large. Withhold the rate if more than 20% are large or three consecutive residuals are large. One disturbed turn can affect two adjacent half-swings.
- Recheck the ordinary recovery slope on the same turns. Retain its refusal if unavailable. Compare supported rates, including directional rates for matching stretches. Flag a spread above 30% of their median, including across local robust rates. Timing and directional conflicts remain visible. No rates are pooled.

The review shows up to twelve stretches. In the ZIP, `manifest.json` keeps `robust_envelope.runs` with the zero-based `timing_run`, exclusive row stop, screening results and reasons. For each evaluated line, `points` stores turn rows, unwrapped ticks in microseconds, elapsed midpoint seconds, amplitude, log residual and large-residual flag. `slope_indices` identifies the points used to construct pairs. The review ID covers this evidence.

## Magnetic winding · M8.5B

In **Advanced → Compare methods and assumptions**, find **Magnetic winding** below the robust envelope. For each cycle, follow the path of two sensor channels around their measured equilibrium. Read the first axis to the right and the second upward. A winding of +1 means one net counterclockwise circuit, −1 means one clockwise circuit and 0 means no net circuit. A path passing too close to equilibrium has an uncertain winding. Opposite directions can cancel within one window.

**What this adds.** A reflected path can preserve the selected scalar signal, timing, spectral peak and decay while reversing the winding. The comparison can distinguish these paths in the fixed XY, XZ and YZ projections. It describes the order of magnetic observations. Changing sensor orientation, channel polarity, field geometry or equilibrium can change the result. It cannot establish probe rotation, mechanical damping or viscosity. It has no weight in selection, trial acceptance or calibration. The M2 finite H0 descriptor and its separate eight-second grid are unchanged.

**Which observations count?** Use post-release rows with measured equilibrium and hold references and consistent signed turn and crossing timing. The chosen weighted or quadratic coordinate determines the turns. Compute the paths from the original retained XYZ counts. Reject gaps, repaired rows, stage changes, clock breaks and unsupported observations. Show the spectrum and robust magnetic loss only when their endpoints match the timing stretch. A shorter decay fit stays unmatched. Winding can still be checked on an irregular clock when an FFT is withheld. Keep conflicts visible and stretches separate.

**How the number is checked**

1. Each overlapping window runs from one observed turn to the next turn of the same direction. Require at least twelve maximum sample spacings per cycle. Use at most 4,096 rows per stretch and 512 windows across a review. Skip stretches that exceed the remaining budget.
2. Subtract the measured equilibrium vector. Divide both coordinates by the larger of their two noise scales in counts. This keeps equal axis scales. Join consecutive points and add a straight closing edge from last to first. The closing edge is a geometric convention for a decaying signal. It adds no measurement or elapsed time.
3. For adjacent vectors `u,v`, add the signed angles `atan2(u₁v₂ − u₂v₁, u·v)`, including closure. Divide by `2π` and check that the result is within `10⁻⁸` of an integer. Reject angular steps over 90° and closing angles over 45°. Repeat with alternate observations, keeping both endpoints. Require the same winding.
4. On **both** grids every edge must stay more than four noise scales from equilibrium, including the nearest point inside each segment. This allows a perturbation radius of two scales per observation and two for the common equilibrium without the polygon crossing zero. It is a sensitivity check, with no probability or confidence level. The direction between samples remains unknown.
5. Require five consecutive resolved overlapping windows. The first, third and fifth cover three cycles without shared interiors. Report the longest such stretch. Disagreement among resolved winding numbers in the same plane triggers a conflict. Different planes need not have the same sign.

For a supported example up to 128 rows, the plot shows every observed point in order, with a start dot, equilibrium cross and dashed closure. The preview lists at most twelve stretches. In the ZIP, `manifest.json` stores `magnetic_winding.runs` linked by `timing_run`. Each plane records its noise scale, support, and full and alternate checks where evaluated. Reproduce the calculation using `clean_x`, `clean_y` and `clean_z` in `processed.csv`, the equilibrium vector and the original row indices from `start` through `stop − 1`.

## Linear damping · M8.5B

Run **Start VibraSense Dev.bat**. In **Advanced**, open a saved experiment under **Experiments & exports**, choose a trial and select **Replay traces**. Open **Inspect signal quality** and expand **Compare methods and assumptions**. Look for **Linear damping** below the magnetic envelope. The ZIP includes the comparison in both quick and refined reviews.

**When to use it.** The trial needs accepted physical buffered data, a current [signed ruler](M8_RULER.md) rechecked against the same apparatus and references, measured equilibrium, a recorded release and a complete clock without repairs or gaps. A magnetic fit alone cannot supply displacement. A water archive, a simulation or a RAW1 recording without this ruler will explain the refusal. Existing method choices, trial acceptance and viscosity reporting remain independent.

**Reading the results.** Assume free, underdamped motion around the measured equilibrium with constant effective inertia, a linear spring and total linear loss. The comparison uses the supported part of each [ruler envelope](M8_RECOVERY.md). It needs at least six resolved alternating turns on reliable post-release rows. No fit crosses a stage boundary. Conflicting stretches remain separate.

| Quantity | Meaning and calculation |
| --- | --- |
| Half-period `h` and half-cycle loss `d` | Regress elapsed seconds and log absolute displacement on successive turn number. Use the time slope for `h` and the negative log slope for `d`. |
| Mechanical decay `β` in 1/s | `d/h`. Compare with the existing slope from differences between turns. |
| Frequencies in rad/s | Damped `ωd = π/h` and natural `ω₀ = √(ωd² + β²)`. |
| Damping ratio `ζ` | `β/ω₀`, dimensionless. |
| Total coefficient `c` in N·s/m | Assume the measured static stiffness `k` applies during motion. Infer `m_eff = k/ω₀²` and `c = 2βm_eff`. This includes every linear loss mechanism and cannot isolate viscosity. |

The coefficient also requires measured stiffness, moving mass and uncertainties from the ruler setup. The moving mass checks the implied inertia. Withhold the coefficient if the central inertia is smaller, and flag conflict if even its upper limit is below the lower mass limit. The model assumes nonnegative added inertia.

**Checks.** Vary every turn time by one largest observed tick interval and every displacement by twice the ruler uncertainty to allow for both position and equilibrium. Bound both regression slopes by perturbing each observation according to its slope weight. Propagate the extrema through the equations with the recorded stiffness uncertainty. Require positive lower loss and at least eight samples per cycle under that timing check. These sensitivity ranges assume fixed turn selection and model form. They have no statistical confidence level.

Fit `exp(−βt) [A cos(ωd t) + B sin(ωd t)]` directly to all displacement rows relative to equilibrium, with time zero at the first supported turn. This two-column least-squares projection uses no iterative optimizer. Require full rank and condition number at most 1,000. Withhold for RMS above the larger of two ruler uncertainties and 2.5% of displacement span, or a maximum absolute residual above the larger of four uncertainties and 8% of span. Rate disagreement above 30% or frequency disagreement above 10% with the ruler checks flags conflict.

The screen shows up to twelve stretches. In `manifest.json`, `linear_damping.runs` identifies each zero-based `recovery.mechanical_sections` index. For each projection, `residuals_mm` follows `processed.csv` from `start` through `stop − 1`. Each value is observed displacement relative to equilibrium minus the model prediction. The review ID binds the fit, setup inputs and original evidence.

## Weak-form comparison · M8.5B

Follow the **Linear damping** steps above. In **Compare methods and assumptions**, look for **Weak-form comparison**. It appears in the quick review and remains unchanged after **Refine**. Compare the two β estimates on the same rows. The turn method measures the decline of successive extrema. The weak method uses the displacement throughout each supported window, moving the derivatives onto known smooth functions to avoid differentiating noisy positions.

**When to use it.** This comparison inherits the signed ruler, setup, uncertainty, measured zero, release and continuity checks above. Each conditional linear stretch needs at least seven alternating turns, at most 4,096 rows and at least 16 sample spacings per cycle using the largest spacing in each window. Each window runs from one turn through the fourth following turn. Advancing one turn at a time produces overlapping two-cycle windows. These windows share observations.

**Equations.** Assume free linear motion `x″ + 2βx′ + κx = 0`, with displacement x in mm relative to measured equilibrium, time in seconds and `κ = ω₀²`. For each window map actual elapsed time linearly to `z` from −1 to 1. Multiply the taper `w = (1 − z²)⁴` separately by `cos(2πz)` and `sin(2πz)`. Each resulting test function φ and its first derivative vanish at both ends. Integration by parts removes the boundary terms.

For each test, compute the following integrals by the trapezoidal rule using the recorded timestamps. Divide each integral by the integrated taper area.

| Moment | Integrand | Units |
| --- | --- | --- |
| M₀ | x φ | mm |
| M₁ | x φ′ | mm/s |
| M₂ | x φ″ | mm/s² |

Solve `−2 M₁ β + M₀ κ = −M₂` across all tests by direct least squares with column scaling and singular value decomposition. The fit has no iterative optimizer. Require the RMS of M₀ to exceed ruler uncertainty and the scaled condition number to be at most 100. Each residual is `M₂ − 2 M₁ β + M₀ κ`. Withhold if the residual norm exceeds 5% of the M₂ norm.

**Stability and sensitivity.** Compare the first and last equal-sized groups of windows, omitting the central window for an odd count. Reject a common rate for nonpositive group rates or a spread over 30% of their median. Repeat the full solve on alternate observations including both endpoints in every window. Add the absolute change in each parameter to a first-order ruler sensitivity. The latter propagates one uncertainty per recorded position and one for the shared equilibrium through both sides of the equations, combining the effects of each shared row before taking absolute values.

Require positive decay and underdamped motion throughout the resulting ranges. Flag differences from the turn result over 30% for β or 10% for natural angular frequency. Keep incompatible stretches separate. The total coefficient `2kβ/κ` in N·s/m also uses the measured stiffness k and its uncertainty. Check that the inferred inertia `k/κ` reaches the measured moving mass. These ranges assume fixed turn selection and constant stiffness and inertia. They carry no confidence level and cannot establish viscosity.

**Export.** The screen shows up to twelve stretches. In `manifest.json`, each `weak_form.runs` entry links to `linear_damping.runs` by `linear_run`. For solved windows, `windows` records the zero-based start, exclusive stop, elapsed seconds, cosine and sine moment triples and both residuals. `quadrature_change` and `ruler_sensitivity` follow the order β and κ.

## Energy dissipation · M8.5B

Follow the **Linear damping** steps above. Find **Energy dissipation** below the weak-form results. It is available in both quick and refined reviews. Read the first and last spring energies, the net change and the number of unresolved half-swings. A net loss can be clear even when a small change between two adjacent turns remains uncertain. The display uses microjoules (µJ). The ZIP stores joules (J).

**Physical requirements.** Use the same accepted physical trial, measured zero, rechecked signed ruler, uninterrupted post-release rows and measured spring setup as the turn comparison. The restoring force is assumed to follow `F = −kx` about equilibrium, using the stiffness from the measured loading and unloading curves. This assumes constant background forces, no external work and a linear spring throughout the observed travel. The comparison treats each sampled turn as an approximation to an extremum with negligible speed. Loss includes every damping mechanism. It cannot establish viscosity. The M2 Direct energy magnetic inputs remain separate.

**How to read the balance**

1. Convert signed displacement from equilibrium to metres. At each turn calculate `E = kx²/2`. For every adjacent pair retain the signed difference `Eᵢ − Eᵢ₊₁`. Half-swings share an endpoint but no time interval. The differences sum to the first energy minus the last energy.
2. On each half-swing calculate `Q = Σ (Δx)²/Δt` in m²/s using every original timestamp. This approximates the integral of squared speed with the mean speed on each interval. Repeat on alternate observations, always keeping both turns. Require at least eight sample spacings per half-swing using its largest spacing and at most 4,096 rows per stretch.
3. Compare measured changes with the dissipated work `cQ` predicted separately by the turn and available weak-form coefficients on the same rows. For the balance itself, divide net loss by total Q to estimate the equivalent viscous coefficient in N·s/m. The calculation is direct. Each residual is the signed half-swing loss minus predicted work.
4. Withhold a common coefficient if the net loss or Q is unresolved, the alternate-row total changes by more than 10%, or the balance residual norm exceeds 20% of the observed change norm. Flag resolved energy growth, conflicting oscillator evidence and coefficient disagreements over 30%. Keep stretches separate.

**Sensitivity.** At each turn allow a ruler uncertainty for position, another for equilibrium and the largest adjacent position change within the stretch for turn localization. Bound the squared-height difference with the same stiffness at both ends, including the measured stiffness uncertainty. A range spanning zero leaves that half-swing unresolved.

For Q, a common zero shift cancels. With ruler uncertainty `u` in metres and successive interval velocities `v`, pad the velocity sequence with zero at both ends. The linear perturbation is bounded by `2u Σ |Δv|` after combining contributions from shared positions. Add `4u² Σ 1/Δt` to the upper limit for squared errors. Widen both limits by the alternate-row change. Divide opposite net-loss and Q limits to obtain the coefficient range. These are sensitivity checks at fixed timestamps and turn selection. They have no confidence level and cannot account for an incorrect force law or unobserved motion between samples.

The preview shows up to twelve stretches. In `manifest.json`, `energy_loss.runs` links to `linear_damping.runs` by `linear_run`. Each evaluated balance retains `turns` and `half_swings` with original row indices, exclusive stops, clocks, sensitivity ranges and both integration results. Model residual arrays follow the half-swings in order. An unresolved or growing change is never replaced with zero.

## Nonlinear damping · M8.5B

Under **Linear damping**, look for **Nonlinear damping · ready**. Choose the button mentioning **compare drag** to fit both models. The quick review only checks eligibility. A withheld result explains why the evidence cannot support an additional drag term. A conditional result describes this stretch under the assumptions below. It cannot establish fluid viscosity or qualify a trial.

**Which observations count?** Use the same signed displacement, measured zero, post-release rows, original timestamps, stiffness and moving mass as the linear comparison. Require a supported recovery envelope, at least three full cycles and a successful displacement projection. Large residuals in that projection are a reason to try the nonlinear model. Calibration problems, growth, unresolved loss, timing gaps, substituted samples and conflicting mechanical evidence still block the comparison.

For displacement `x` in metres relative to equilibrium, fit the free-motion equation `x″ + 2βx′ + q|x′|x′ + ω₀²x = 0`. The added term opposes motion in either direction. Assume a linear spring and constant effective inertia throughout the stretch.

| Readout | Interpretation |
| --- | --- |
| Linear refit | Estimate initial displacement, initial velocity, natural angular frequency ω₀ and linear decay β with q fixed at zero. The original turn estimate remains available above. |
| Linear plus quadratic | Fit the same four parameters and q in inverse metres. β in inverse seconds describes the linear component only. |
| Quadratic coefficient | Multiply q by the inferred effective mass `k/ω₀²` to obtain kg/m. Withhold if this inertia is below the measured moving mass. |
| RMS and AICc improvement | Subtract the extended model's value from the linear refit's value on identical rows. Positive values favor the added term. |

Both fits use bounded least squares and fourth-order Runge–Kutta integration on the recorded clock. The step limit is 0.08 radians at the reference natural frequency inferred from the turns. Halving the integration step must change predicted displacement by at most a tenth of the ruler uncertainty. The review checks up to four eligible stretches, each with at most 4,096 rows, 8,192 integration steps and 40 solver evaluations per model. It rejects failed convergence, active bounds or a column-scaled Jacobian condition number above 1,000.

The corrected Akaike information criterion (AICc) counts residual variance along with the four or five fitted motion parameters. It assumes independent Gaussian errors. Correlated residuals can make the score optimistic. Require an improvement of at least six points and an RMS reduction of at least 20% and one ruler uncertainty. The extended fit must also pass the linear comparison's absolute and RMS residual checks.

The local sensitivity calculation uses the linearized least-squares response to a one-uncertainty shift of each ruler observation and the shared zero, with a floor from residual RMS. Require positive β and q and underdamped linear dynamics throughout these ranges. The coefficient range also varies stiffness and ω₀. These ranges exclude model error and carry no confidence level. Estimates of q differing by over 30% of their median across stretches flag conflict. No estimates are pooled.

The ZIP manifest's `nonlinear_damping.runs` links each result to `linear_damping.runs` by zero-based `linear_run`. The refined export retains the candidate parameters and checks, including rejected fits where available. Each `residuals_mm` array uses observed minus predicted displacement from `start` through `stop − 1` in `processed.csv`. Read the stretch decision before using a candidate. Only a conditional stretch reports a quadratic coefficient.

## Nonlinear inverse model · M8.5B

Open **Advanced → Compare methods and assumptions**. When **Nonlinear inverse model · ready** appears, choose the button mentioning **spring**. The app tests whether the recorded position changes are consistent with a spring that stiffens or softens at larger displacements. A positive cubic coefficient means hardening. A negative one means softening over this observed travel. A withheld result explains why a simpler model is adequate or why the effects cannot be separated.

**What the fit assumes**

The signed ruler, measured equilibrium, release, setup, post-release rows, clock and data quality requirements are the same as for the linear and quadratic drag comparison above. Use the measured stiffness `k` as the small-displacement stiffness. Assume free motion with constant effective mass `m` and restoring force `kx + k₃x³`. The apparatus can have other sources of nonlinearity. The fit alone cannot attribute the effect to a particular component, validate a spring calibration or measure viscosity.

For position `x` in metres and time in seconds, integrate `x″ + 2βx′ + q|x′|x′ + ω₀² x (1 + k₃x²/k) = 0`. Fit initial position and velocity, linear natural angular frequency `ω₀` (rad/s), linear decay `β` (1/s) and cubic stiffness `k₃` (N/m³). First set `q = 0`, then fit quadratic drag per mass `q` (1/m) if the five-parameter fit leaves enough residual motion. Inertia follows from `m = k/ω₀²`. The trajectory identifies the ratio `k₃/k`. Reporting `k₃` requires the independently measured `k`.

**How the app checks identifiability**

1. Use the original timestamps, same integration grid and measured zero as the linear refit. Normalize position by the observed peak absolute displacement `L` in metres and time by the inverse turn-based natural frequency `1/Ω`. Retain the bounds on initial position (±1.5), velocity (±1), `ω₀/Ω` (0.9–1.1), `β/Ω` (0–0.5) and `qL` (0–1). Bound `h = k₃L²/k` from −0.22 to 0.40. Start from the linear refit with `h` equal to −0.08 and +0.14. The joint model starts with 60% of the reference decay and `qL` equal to 0.015 and 0.10 respectively.
2. Require both starts to converge within 40 evaluations each, away from bounds. Reject a scaled Jacobian condition above 1,000 or a change over one tenth of the ruler uncertainty when halving the integration step. The two estimates of each material or loss parameter must agree within 3% of the better fit. This checks local stability and cannot guarantee a unique global solution.
3. Retain a simpler fit already within one ruler uncertainty. Treat quadratic drag at its lower bound alone as zero drag. For each additional term require at least six AICc units and an RMS decrease of both 20% and one ruler uncertainty against each simpler alternative on the same rows. Only run the joint model if the cubic spring with linear loss still leaves RMS above one uncertainty. Keep competing history or likelihood support separate. Preserve earlier linear, energy and weak-form decisions.
4. Require resolved cubic stiffness, positive linear decay, underdamped motion and, for the joint fit, separately resolved positive quadratic drag. Apply the existing linear residual limits and measured moving-mass check. Screen the tangent stiffness `k + 3k₃x²` for positivity through the observed excursion plus two ruler uncertainties. Propagate the local Jacobian sensitivity for `h` and the measured stiffness range through `k₃ = kh/L²`, evaluating all four endpoints. Keep stretches separate and flag differences over 30% of the median absolute cubic coefficient.

**Reading the evidence**

The sensitivity ranges have no assigned confidence level. The preview shows up to twelve stretches. In `manifest.json`, `nonlinear_inverse.runs` links to the original turn and drag fits by `linear_run`. Check `status` and `selected` before interpreting a fit. Candidate records `cubic` and `joint` preserve available normalized starts, convergence, sensitivities, improvement checks and observed minus predicted `residuals_mm` in original row order from `start` through `stop − 1`. A missing joint fit does not establish zero quadratic drag.

## History-dependent damping · M8.5B

In **Advanced**, open **Compare methods and assumptions**. When **History-dependent damping · ready** appears, choose the button mentioning **memory**. Quick review only checks eligibility. Refinement asks whether a fading effect of earlier velocity explains the observed motion better than ordinary linear damping. A conditional result describes one stretch under the assumptions below. It cannot identify a fluid, establish viscosity or qualify a trial.

**Which rows count?** The comparison uses the exact signed ruler rows, timestamps, measured equilibrium, release, setup and linear refit from the nonlinear comparison above. It requires a stable recorded hold of at least 20 rows ending within five samples of the release cue. The hold must span at most four ruler uncertainties in position and its median must be more than four from equilibrium. Retain the observed cue transition. Require continuous reliable post-release motion through the first fitted turn. A missing hold, gap, repair, unstable equilibrium or expired ruler prevents inference. A linear refit already within one ruler uncertainty leaves no resolvable gain.

**One memory time.** With position `x` and memory `h` in mm, solve `x″ + ω₀²x + g h = 0` and `h′ = x′ − h/τ`. Each past velocity contribution decays exponentially. The relaxation time `τ` is in seconds and the coupling `g` is in 1/s². This model assumes a linear spring and constant effective inertia. It assigns all loss to one memory term. Adding a free instantaneous drag coefficient would leave the three poles insufficient to identify all four material and inertia parameters. The M2 fractional weak-form research stays separate.

Fit the exact underdamped solution `exp(−βt) [A cos(wt) + B sin(wt)] + C exp(−λt)` at the observed ticks, starting the clock at the first fitted turn. The six free parameters allow nonzero initial velocity and memory. The real transient rate `λ` differs from the memory rate. Matching the characteristic polynomial gives

- `r = 1/τ = λ + 2β`
- `ω₀² = (w² + β²) λ/r`
- `g = 2β [(w² + β²)/r + λ]`

Position and velocity at the first turn are `A + C` and `wB − βA − λC`. Infer the initial memory from the acceleration of the fitted solution. Independently integrate the observed position increments from the beginning of the hold through that turn, using constant velocity within each measured time step. At the start of the hold assume an unknown memory magnitude bounded by twice the largest observed excursion from equilibrium through the first turn. Its possible contribution shrinks by `exp(−rT)` over the preceding duration `T`. Require at least three nominal relaxation times. Reject a change above one ruler uncertainty when repeating on alternate rows. Flag a conflict when the fitted memory differs from the integrated motion by more than the surviving contribution, two ruler uncertainties and the grid change together.

**How to read the result**

- Start the solver at the reciprocal fit duration and at half the linear damped angular frequency. Require both fits to converge within 50 evaluations each, away from bounds, with transient rates agreeing within 5%. Require a scaled condition number at most 1,000, two transient decay times within the stretch and at least four maximum sample intervals per nominal relaxation time.
- Compare the six parameters with the four-parameter linear refit using the same residual definition and AICc convention. Require at least six AICc units and an RMS reduction of at least 20% and one ruler uncertainty. Apply the linear residual limits and check implied inertia against measured moving mass. Keep incompatible histories, competing quadratic support and estimates differing by over 30% of the median separate.
- The local Jacobian maps independent position errors and a common equilibrium error through the fit. Use the larger of this absolute sensitivity and the RMS residual scaled by each influence row norm. Withhold unresolved transient amplitude or rates. Propagate the resulting parameter intervals through the rate and coupling expressions. These ranges have no confidence level. The hold and sampling checks use the central fit. Slow memory, a weak transient or uncertain earlier motion can leave a wide range even with small residuals.

The preview shows up to twelve stretches. In `manifest.json`, `history_damping.runs` uses `linear_run` to reference the original turn projection and the matching `nonlinear_damping.runs` linear refit. Check `status` and `reason` before reading the candidate. The ZIP preserves available solver starts, modal parameters, initial state, history check and observed minus fitted `memory.residuals_mm` from `start` through `stop − 1`. Only a conditional stretch reports a relaxation time and coupling.

## Decay likelihood · M8.5B

Under **Advanced → Compare methods and assumptions**, look for **Decay likelihood · ready**. Choose the button mentioning **decay** to refine the review. The estimate describes how fast the oscillation amplitude falls per second under the free linear model. A wider support interval means these observations distinguish fewer of the nearby rates. Check the second interval to see what happens if the assumed displacement noise doubles.

The calculation requires a conditional turn estimate, matching spring and moving mass, and a successful linear refit on the same rechecked signed displacement rows. The recorded release, measured equilibrium, timing, uncertainty and three-cycle requirements of the linear and nonlinear comparisons apply. Repaired and discontinuous spans are excluded. Conflicts in the mechanical comparisons or support for quadratic drag or memory on the same stretch prevent a single linear interpretation. This calculation has no weight in trial acceptance or viscosity reporting.

**What the interval means**

1. Set `t = 0` at the first fitted row and use elapsed seconds from the actual timestamps. Fit `x(t) = exp(−βt) [A cos(ωt) + B sin(ωt)]` to displacement about measured equilibrium. The decay rate β is in 1/s. The two amplitudes in mm allow free initial position and velocity. The damped angular frequency ω is in rad/s.
2. Assume independent Gaussian position errors with a common working scale σ equal to the ruler uncertainty in mm. This is a noise scenario. Ruler verification does not establish an independent Gaussian standard deviation. No priors are used. For each candidate β, solve for A and B by least squares and minimize the residual sum of squares over ω. The resulting log likelihood drop is `[RSS(β) − RSS(best)] / (2σ²)`.
3. Find the local limits where the drop equals `ln(8)`. Rates inside have at least one eighth of the maximum likelihood under these assumptions. The factor eight is a display convention. This interval has no assigned confidence level or posterior probability. Repeat at twice σ. Separately shift the shared equilibrium by one ruler uncertainty in each direction and refit. The noise intervals leave the measured equilibrium fixed.

**Checks before reporting**

- Keep the observed oscillation count. Search within 10% of the turn angular frequency and at most a quarter cycle of accumulated phase difference. Bound β between zero and half the turn estimate of natural angular frequency. Require the turn and numerical refit starts to agree within a relative 0.00001 on rate and frequency. Reject a scaled Jacobian condition above 1,000. Each optimizer has a budget of 48 evaluations and each support edge has a budget of 40 root iterations.
- Withhold the range if the residual RMS exceeds 2σ, the absolute mean exceeds `4σ/√n`, or absolute centered residual autocorrelation exceeds `3.5/√n` at any of the first ten available lags up to one fifth of the row count. Skip the correlation calculation for numerical remnants below `10⁻¹⁰` of peak displacement. These screens can flag dependence. Passing them cannot prove independence.
- Check the implied inertia `k/(β² + ω²)` against moving mass and compare the fitted rate with the turn and numerical refit sensitivity. Reject ambiguous optima, inconsistent equilibrium shifts, failure to bracket either support range, or a supported frequency at the search boundary. Keep stretches separate and flag differences exceeding 30% of the median.

The preview shows at most twelve stretches. In the ZIP, `manifest.json` stores `likelihood.runs` linked to the turn and numerical refit by `linear_run`. Each fit uses `start` through `stop − 1` in `processed.csv`. Inspect `status` and `reason` first. Available evidence includes the two solver starts, observed minus fitted `residuals_mm`, lag correlations, `zero_checks`, and a sorted `profile` of evaluated rates, optimized frequencies, residual sums and log likelihood drops at the original σ. The evaluated points are unevenly spaced. Partial solver evidence can remain after a refusal.

## Overdamped relaxation · M8.5B

For a sustained, nonoscillating return, open **Advanced → Compare methods and assumptions**. When **Overdamped relaxation · ready** appears, choose **Refine exponential tail and compare return rates**. The original 80% to 40% drop and the existing exponential tail decision stay visible. The new comparison includes the early observations where a fast mode may be strongest.

**Reading the result**

- **One rate** means the observed return is adequately described by a single exponential. One rate alone cannot separate inertia and damping.
- **Two rates** means two decays can be separated under the stated assumptions. The solid curve shows their sum. The dashed curve shows the single exponential fitted on the same observations. The dots show up to 160 original magnetic observations, with more detail near release. The fit uses every eligible row.
- **Withheld** includes short returns, weak modes and cases where nearly equal rates resemble a repeated root. **Conflict** preserves incompatible timing or ruler evidence. No choice changes the original trial or establishes fluid viscosity.

**Observed support.** Require the existing signed, reference-based magnetic drop and eligibility for an exponential tail. Start at the recorded release and stop at the same exclusive end as the tail fit. Exclude any terminal rest candidate. Require 60 to 4,096 continuous reliable original rows, no later movement stage, no known incomplete recording, no repairs or clock breaks, and measured equilibrium and hold. Require an initial excursion of at least 20 uncertainty scales and the final ten-row median within 5% of the initial excursion. Screen for overshoot beyond four scales or renewed growth exceeding the larger of 4% of the starting value and eight scales.

**Models.** Use elapsed seconds from the original ticks. Fix the measured equilibrium at zero and orient the initial return positively. The magnetic coordinate is a fraction of the held signal. The independent signed ruler coordinate is in mm. The stored sign restores the original direction. For each coordinate use its own noise or uncertainty scale `u`.

| Model | Return | Initial position and velocity |
|---|---|---|
| One rate | `A exp(−rt)` | `A` and `−rA` |
| Repeated root | `(A + Bt) exp(−rt)` | `A` and `B − rA` |
| Two rates | `A exp(−rt) + B exp(−st)`, `0 < r < s` | `A + B` and `−rA − sB` |

Rates are in 1/s. Amplitudes have the coordinate unit except for `B` in the repeated-root model, which is in coordinate units per second. A negative fast amplitude can describe release from rest. The fit does not require zero initial speed. The ZIP also retains the existing unit-displacement, zero-speed magnetic fit on these rows as a comparison.

**Identifiability and residuals**

1. Solve amplitudes by linear least squares at each rate proposal. Optimize log slow rate and, where applicable, log positive gap `s − r`. Bound each between `0.05 / duration` and `1 / (4 × largest sampling interval)`, and reject a fast rate above that upper limit. Seed from `ln(2) / observed drop time`. Use one start for the single rate, two for the repeated root and three for the two-rate solution. Allow 70 evaluations per start. For two rates require two interior solutions within one uncertainty scale of the best RMS. All starts within that tolerance must agree on both rates to 3%.
2. Retain a supported single rate when adequate. Otherwise compare against the repeated root, which can mimic nearly coincident rates. Require the two-rate return to improve both simpler fits by at least six AICc units and reduce RMS by at least 20% and one uncertainty scale. AICc counts residual variance. The original robust tail uses a different starting row. Compare RMS on those shared rows separately.
3. Require two observed slow time constants and a scaled Jacobian condition at most 1,000. Compute first-order sensitivities from independent position changes and a shared zero shift of size `u`. Use the larger of that envelope and the RMS-based local change. Require resolved amplitudes, a positive slow rate and disjoint rate ranges. Reject large, structured or reversing residual patterns. The RMS limit is `2u` and the absolute lag-one limit is 0.55, with correlation suppressed below `0.25u` RMS. Check fitted magnetic drop time against the observed crossing interval within 20% or two maximum sample spacings, whichever is larger.
4. A mechanical result also requires the complete accepted buffered trial, rechecked signed ruler, measured zero, matching spring, moving mass and uncertainties. Fit displacement on the same interval. Keep inconsistent rates or implausible inertia separate. For a free linear spring of stiffness `k` and constant effective inertia, `m = k/(rs)`, `β = (r+s)/2`, `ζ = β/√(rs)` and total `c = k(1/r + 1/s)` in N·s/m. Evaluate the ranges over the rate and stiffness bounds. These local sensitivity ranges have no confidence level.

The ZIP stores `relaxation` in `manifest.json`. Each fit uses `start` through `stop − 1` in `processed.csv`. The original single exponential begins at `tail_start`. Read status and reason before interpreting candidate rates. The manifest includes solver starts, residuals in observation order (observed minus fitted), sensitivities, comparison gains and prior tail evidence where available. The two-rate start and solution vectors contain slow rate and positive gap.

## Reading the decision

| Observations | Quick choice | What to check |
|---|---|---|
| Clear alternating turns | Same-direction turn timing on observed timestamps | Clock spacing and period spread |
| Noisy or sparse turns on a regular clock | Compare spectral peaks in the full block and each half | Agreement, peak concentration and time resolution |
| Opposite references resolve a curved XYZ path | Repeat timing in a dimensionless three-reference coordinate | Path coverage and agreement with the direct magnetic signal |
| Atypical swing shape or large transverse motion | Compare timing where possible and limit interpretation | A single oscillator can be a poor description even with a strong signal |
| Sustained return through 80% and 40% of a measured hold | Elapsed time between crossings | A nonoscillating response alone cannot distinguish critical from overdamped motion |
| Contradictory rhythms or insufficient evidence | No single frequency | Review individual stretches, the marker, gaps and reference choices |

A rechecked signed ruler, its conditional mechanical envelope and the empirical sample report are separate methods. Their eligibility comes from the [recovery gates](M8_RECOVERY.md). The quick choice and the fitted magnetic rate cannot qualify a physical experiment, change trial acceptance or supply a viscosity calibration.

## Screening rules

- Turn timing uses the existing retained observations and [recovery checks](M8_RECOVERY.md). Without a reliable equilibrium and hold the preprocessing step can select a relative projection. That signal has no known 80% or 40% level.
- Use the curved coordinate only when its quadratic term resolves at least six noise scales, the absolute projected curvature is at least 0.04 or transverse departure reaches six noise scales, and at least 95% of eligible motion rows match the bounded XYZ path. Use a conservative projected noise scale at the least sensitive end. Large unaccounted transverse motion limits interpretation to projected timing.
- A comparison uses up to 4,096 consecutive retained rows in one stage and clock segment. The selector ranks eligible blocks by summed squared variation about their own mean. No fit uses a reconstructed value. A short run of noisy turns can use its enclosing contiguous block for spectral comparison. Quick turn timing can still cite multiple compatible stretches.
- Check a spectrum when turns are absent, signal standard deviation falls below 12 projected noise scales, timing sensitivity exceeds 6% of frequency, or a strong signal has a half-swing shape RMS above 8% of swing height. Timing sensitivity uses the larger of observed local frequency spread from the selected frequency and a one-tick period perturbation to first order.
- Require at least 96 rows, signal standard deviation at least twice the noise, spacing deviations within 5% of the mean and accumulated deviation within a quarter tick of the uniform grid. Use a Hann window, a weighted mean subtraction and a log-power peak interpolation. Each peak bin must represent at least three cycles and its three-bin neighborhood must contain at least 45% of non-DC power. Require eight samples per cycle and frequency agreement within 10%. Spectral sensitivity uses the larger of half a frequency bin and the split peak spread. These screens cannot exclude aliasing.
- Conflicting supported estimates stay separate. A weak or inconsistent spectrum cannot replace a supported observed timing estimate. Quick review runs no optimizer. No M2 job or simulation is started.

## Optional fits

The oscillatory candidate fits a constant offset plus sine and cosine components with a common exponential decay. It needs three observed cycles above noise and starts near the selected frequency. The tail candidate fits a single exponential toward the measured equilibrium starting at the 80% crossing. It needs at least 40 retained rows and support beyond the lower crossing. Both use original timestamps, a robust soft L1 loss and a limit of 70 solver evaluations.

Check convergence, inactive bounds, the condition number of the column-scaled Jacobian (at most 1,000), residual RMS relative to signal span and lag-one residual correlation. RMS must remain within twice the projected noise fraction with a floor of 2.5% and a ceiling of 18%. Correlation magnitude must be at most 0.55. Below one quarter of the noise scale the correlation check is suppressed.

Local standard errors use the linearized solver Jacobian with a residual scale no smaller than projected noise. Require a rate times observed duration of at least 0.15, rate standard error within 25% and frequency standard error within 3%. Compare fitted frequency, magnetic loss when available and relaxation half-life against their quick counterparts within 10%, 30% and 20% respectively. These are diagnostic rejection rules. They do not provide confidence coverage or instrument accuracy.

## M2 frequency comparison · M8.5A

On a sealed RAW1 recording, choose **Refine with damped sinusoid** when offered. In **Compare methods and assumptions**, the M2 panel lists turning-point, rising zero-crossing, autocorrelation and periodogram estimates in Hz. A warning indicates a spread over 10% of their median. No estimate is averaged into the selected result.

The comparison requires a completed recording with verified settings, a resolved release, a measured equilibrium and hold, and at least 100 consecutive retained post-release rows at 80–120 Hz. The reference separation must reach 250 counts with a signal-to-noise ratio of at least 20. Reference and input vectors must stay below 18,000 counts per axis. Unavailable comparisons carry a reason.

The input is the M8 noise-weighted signed projection on the fit interval, oriented so either initial hold is +1. M2 interpolates within that interval onto an equally spaced grid of the same length and applies its nine-point cubic Savitzky–Golay filter. The original observations remain unchanged. The refined manifest includes `selection.m2_spectral` with source bounds, reference IDs, grid rate, filter settings and individual estimates when available.

## MathLab persistent peaks and troughs · M8.5A

On a sealed RAW1 recording, select **Refine with damped sinusoid**. The topology comparison starts at the selected release, even when the model fit starts later. It requires a completed recording, verified settings, an estimated equilibrium followed by a matching hold and eight seconds of uninterrupted, retained XYZ observations. A missing or repaired row, another reference window, a clock break or an unsupported field makes this comparison unavailable.

The input must have a median sampling rate of 80–120 Hz, individual tick intervals of 5–15 ms, reference separation of at least 300 counts, reference signal-to-noise ratio of at least 20 and absolute axis readings below 18,000 counts. MathLab also checks release alignment, field jumps, cross-axis motion and any opposite reference. Each stroke direction is normalized so its initial hold is +1. With a matched opposite hold, the original quadratic correction uses the measured curvature limited to the range −0.45 to 0.30.

MathLab uses a three-point median, a 161-point grid at 0.05 s spacing and a five-point quadratic Savitzky–Golay filter. Finite H0 persistence measures the prominence of peaks and troughs in normalized amplitude units. The threshold is 0.025. Counts can differ because the turning-point calculation excludes endpoints and enforces spacing. An unavailable frequency or log-amplitude fit appears as a dash. The magnetic loss rate describes the decline of log absolute amplitude and can be negative for growth. It does not establish mechanical damping.

The refined manifest records `selection.mathlab_topology` with the supporting row range, reference IDs, grid, curvature, rates, fit quality and lifetime summaries, or a reason for withholding the comparison. No topology result changes trial acceptance, method selection or viscosity.

## MathLab nearest synthetic examples · M8.5A

On a guided RAW1 recording, choose **Refine with damped sinusoid** when available. Expand **Compare methods and assumptions**. The k-nearest-neighbors (kNN) comparison shows how closely the recorded inputs resemble simulations used by the original M2 model.

The comparison uses the same verified eight-second release and reference checks as the topology comparison. It also needs a liquid sample with independently entered density of 700–1,600 kg/m³ saved at recording time and a measured hold of 3–45 mm. It never substitutes the planned stroke or reads a later sample edit. Dry controls, missing or repaired motion rows, and an unverified model file prevent this comparison.

The original kNN design uses the 161 magnetic samples before the topology curvature correction. It combines the magnetic descriptors, density and stroke into 52 inputs. Each is centered and scaled using the original training data, then limited to ±8 standardized units for the distance calculation. The display counts inputs outside the stored training ranges before clipping and reports clipping separately. Distances are Euclidean and unitless. The range covers the nearest through the 24th nearest of 1,080 synthetic training examples. Smaller values indicate closer inputs. There is no validated distance threshold for a reliable result.

The [M2 held-out simulation audit](../../evidence/m2/surrogates.json) found a 91.48% median absolute percentage error for kNN. RAW1 lacks the required pair of probe readings. The comparison reads only the model's input scaling and training features and never uses viscosity targets. It has zero decision weight. The refined manifest records `selection.mathlab_knn` with the model hash, supporting rows, reference IDs, input units, zero-based training indices and distances, or the reason the comparison was withheld.

## MathLab Direct energy · M8.5A

In **Advanced**, choose **Refine with damped sinusoid** when offered. Expand **Compare methods and assumptions** and then **MathLab Direct energy**. The panel shows what can be checked from this release and why physical inference remains unavailable.

The adapter uses the same verified eight seconds as the topology comparison. It projects the retained XYZ counts from equilibrium toward the initial hold, assigning the hold a value of +1 in either direction. The original Direct energy calculation uses a three-sample median and interpolation to 801 points spaced 10 ms apart. Its input comes from the recorded timestamps and XYZ rows. The 161-point topology grid has a different time step.

| Check | What to review |
| --- | --- |
| Sample and stroke | Record independent liquid density from 700 to 1,600 kg/m³ and a measured hold from 3 to 45 mm. The model needs stroke in meters, so 12.1 mm becomes 0.0121 m. |
| Step or spike | The largest absolute residual from a nine-sample quadratic smooth exceeds 3.2% of the hold. The check excludes eight rows at each end. |
| Offset or slow relaxation | The final 50 grid samples have an absolute median above 6.5% and standard deviation below 1% of the hold. Review equilibrium and duration. |
| Opposite hold | Mark a distinct, nonoverlapping hold on the other side at equal distance with the same equilibrium. Direct energy requires measured curvature from −0.45 to 0.30. |
| Hold bracket | Check how far the waveform exceeds the range between the two holds. The RAW1 limit is the smaller of 1% and four divided by the RAW1 reference signal-to-noise ratio. M2 uses its own buffered noise estimate. |

RAW1 lacks paired probe temperatures. This review also lacks an independently calibrated mechanical and magnetic profile tied to the measured setup and orientation. It stops before converting magnetic readings to position or calculating energy or viscosity. The refined manifest stores `selection.direct_energy` with the supporting rows, references, available checks and missing evidence. It has zero decision weight.

## Traceability

The [preprocessing ZIP](M8_PREPROCESSING.md) includes the original CSV, existing aligned series, and `manifest.json`. The `selection` object records the coordinate, candidate decisions, comparison range and fit checks. Curved-coordinate sections have their own turn rows under `selection.curve_sections`. Direct magnetic sections remain under `recovery.sections`. Stops are exclusive in the manifest and inclusive on screen. A refined export binds the original quick review ID to the new decision. Changes to evidence, interpretation or calibration require a refresh.
