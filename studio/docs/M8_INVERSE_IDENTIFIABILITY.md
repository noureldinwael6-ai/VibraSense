# Inverse identifiability

Run **Start VibraSense Dev.bat**. In **Advanced → History**, replay a saved trial and open preprocessing. Under **Compare methods and assumptions**, find **Inverse identifiability** below [Physical uncertainty](M8_PHYSICAL_UNCERTAINTY.md). Refine a provisional review before interpreting it.

## Can the release determine viscosity?

- **Ambiguous** means different parameter choices can explain the same damping. Expand **Why small fluid losses are hard to resolve** to see two examples. A precise estimate of total loss can still leave its components unknown.
- **Conflict** means some evidence disagrees. When only isolated inertia conflicts, the panel retains the timing model as a separate diagnostic. Competing motion fits or incompatible timing, inertia or loss evidence prevent a combined comparison.
- **Withheld** explains which evidence is unavailable. For example, a rate-dependent reference prevents the constant-viscosity comparison. That refusal need not invalidate the timing example.

These checks provide no inverse cP or cSt result. An independent reference or an existing calibrated sample report retains its original basis. To improve separation, constrain mechanical loss and fluid response independently under comparable loading, geometry and temperature. An air control also includes air resistance.

## What the release supports

The review requires the [physical uncertainty checks](M8_PHYSICAL_UNCERTAINTY.md), one matching [force interval](M8_FORCE_BALANCE.md), a supported timing balance and a [mechanical loss comparison](M8_MECHANICAL_LOSS.md) allowing zero sliding friction. It rechecks original signed ruler samples, measured equilibrium, turn energy, calibration and interval identity. Reconstructed, discontinuous or unsupported spans are excluded. Extrapolation beyond the shared spring span remains flagged.

For the linear example the coefficient c in N·s/m is energy loss divided by the integral of squared speed over that interval. Write c = b + f with mechanical background b and fluid contribution f. Both multiply the same speed vector, so the two columns have rank one. Keeping c fixed preserves the predicted force at every row. The 1% and 2% examples illustrate a small fluid share. Neither percentage is fitted.

If b were known exactly, subtracting it amplifies relative error in c by c/f for f > 0. For the recorded sensitivity interval [L,H], zero fluid loss remains possible when b ≥ L, or f/c ≤ (c − L)/c at the nominal point. A wider uncertainty in b could further limit resolution. The threshold is conditional on this linear model and has no statistical coverage guarantee.

## Separate steady-flow test

The second example needs an independent reference with supported temperature and a [steady sphere benchmark](M8_SPHERE_DRAG.md) across the full Reynolds range up to 1,000. An empirical sample estimate cannot validate itself. Unknown behavior requires an explicit Newtonian assumption. Apparent viscosity is excluded.

At the reviewed positive speed U, compare hypothetical constant viscosities μ and 2μ. Only the first uses the supplied reference. The steady resistance coefficient is

`C(U) = b + s · 3πDμ · (1 + 0.15 Re^p)`, with `Re = ρUD/μ` and `p = 0.687`.

D is in m, μ in Pa·s, ρ in kg/m³, U in m/s and C and b in N·s/m. The drag scale s is dimensionless. This is a steady isolated-sphere example. It does not apply a drag law to an oscillation or subtract a steady coefficient from the release.

1. **Fixed scale.** Set s = 1 and b = 0. Evaluate C = F/U with the same speed in numerator and denominator at each monotone input corner. Compare the outer ranges under speed, diameter, density and reference sensitivity. Separation distinguishes these two forward predictions only under the assumed inputs. Overlap alone cannot prove identical curves. At fixed U, D and ρ, the local relative amplification from C to μ is `(1 + x)/(1 + (1 − p)x)` with `x = 0.15 Re^p`. This increases as viscosity decreases within the supported branch.
2. **Free background and scale.** The curve contains only a constant term and a term proportional to `U^p`. For μ take `s = 1` and `b = 3πDμ(2^p − 1)`. For 2μ take `s = 2^(p − 1)` and `b = 0`. Both terms match exactly at every common supported speed. The paired range recomputes b with the same D and μ at each corner. These coefficients demonstrate nonuniqueness under the stated freedom. They establish no actual apparatus background or correction.

## Evidence

The ZIP records `manifest.json → inverse_identifiability` in both review stages. It includes the decision and reason, null viscosity fields and, when supported, the setup, ruler revision, half-open timing rows, ticks, split examples, separate speed rows, reference identifiers, model assumptions and ranges. The review ID covers the result. Raw data, trial acceptance, recovery and method selection stay unchanged.
