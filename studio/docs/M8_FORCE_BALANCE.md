# Signed force balance

Run **Start VibraSense Dev.bat**. In **Advanced → History**, replay a saved trial, open preprocessing and expand **Compare methods and assumptions**. Find **Signed force balance** below **Fluid history force**. Refine a provisional result to check for competing models.

## How to read the result

The check asks whether a linear spring and one equivalent damping force can account for the observed motion under each supported inertia model. It uses the same signed ruler rows for each comparison. Positive displacement points down from measured equilibrium.

- **Timing inertia** is the effective mass inferred from measured stiffness, half-period and amplitude decay. It already represents the whole moving system under the model.
- **Isolated sphere inertia** is an optional alternative. It includes the measured moving assembly and the ideal added mass once. Its assumptions omit walls, end effects and wet attachments. The review keeps a disagreement with timing visible even if the timing model passes.
- **Signed residual** is projected spring force plus projected total damping force minus projected inertial demand. The display shows the projection with the largest absolute discrepancy and its original sign. The units are mN in the review and N in the ZIP. Each projection is a weighted integral over two cycles. Its sign depends on the indicated sine or cosine weighting. It cannot be read as the direction of an instantaneous force.

A **conditional** result means the available model checks passed. A **conflict** means at least one check failed or other motion evidence competes with this model. Review the local values separately. **Withheld** indicates insufficient matching inputs. Missing ideal inertia leaves that alternative unavailable. It does not turn the measured assembly mass alone into an effective mass.

## Which terms enter the comparison

The [calculation](../app/force_balance.py) requires supported [timing](../app/linear_damping.py), [turn energy](../app/energy_loss.py) and [weak-form](../app/weak_form.py) records for a common interval. It checks the calibration, setup, measured equilibrium, ruler revision, original ticks, release, travel and signed moments. It rejects repairs and discontinuities. A warning identifies extrapolation beyond the shared static calibration span. If no independent static load is available, positive spring tension remains an assumption. Evidence of possible post-release slack blocks the comparison.

Weight, buoyancy and static preload cancel about the measured equilibrium under constant immersion. The [linear tension diagnostic](M8_SPRING_TENSION.md) remains separate. The energy-equivalent coefficient is net turn energy loss divided by the integral of squared speed on the same rows. It represents **all** linearized losses. Adding separate [mechanical loss](M8_MECHANICAL_LOSS.md), steady drag or [history](M8_HISTORY_FORCE.md) predictions would count loss twice. Steady speed references and half-swing force means also use different weighting from the force projections. Resolved sliding friction, quadratic drag, memory or cubic stiffness prevents a single linear interpretation.

## Signed projections and sensitivity

For each existing two-cycle weak window, use the same tapered cosine and sine functions φ, normalized by taper area. Both φ and its first derivative vanish at the endpoints. The input x is measured in metres. Trapezoidal integration on recorded timestamps gives the following quantities by integration by parts.

| Term | Projection in N |
|---|---|
| Spring | −k ∫ x φ dt |
| Total damping | +c ∫ x φ′ dt |
| Inertial demand | m ∫ x φ″ dt |

The damping sign follows from moving one derivative from velocity to the test function. No acceleration trace is reconstructed. The weak fit supplies the windows and a consistency check. The [balance](../app/force_balance.py) uses the turn and energy estimates to test these windows without re-fitting their coefficients.

For each projection, the sensitivity calculation uses the stiffness endpoints and the outer ranges of c/k and timing mass divided by k. This keeps a single shared stiffness in all terms. The optional [isolated sphere mass](M8_BUOYANCY.md) varies independently of stiffness. At each combination it collects the signed weights of each original row before applying ruler uncertainty. A shared equilibrium error acts on the sum of the weights. The range also allows for the change on alternate rows with both endpoints retained.

The relative residual is the norm of all residuals divided by the corresponding inertial demand norm. The check flags a value above the existing 5% weak-form limit or any projection whose sensitivity interval excludes zero. It also checks overlap of the available inertia and damping ranges. These are consistency checks on shared data. Overlapping windows are dependent, the ranges carry no statistical coverage guarantee, and a small discrepancy cannot establish a complete physical force balance.

## Download evidence

See [Physical uncertainty](M8_PHYSICAL_UNCERTAINTY.md) for the separate decay ranges and the cancellation of shared stiffness in the timing model.

`manifest.json → force_balance` contains the version, exclusions, release, setup, model decisions and local results. Match `linear_run` to the oscillator, weak and energy records. Each supported inertia model includes all `tests` with original half-open row ranges, phases, force components and residual sensitivity. The browser summarizes up to 12 intervals. The actual `physical_residual_N` stays null. The review leaves raw bytes, the processed time series, recovery, model selection and trial acceptance unchanged.
