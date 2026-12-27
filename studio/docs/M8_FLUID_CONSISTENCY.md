# Sphere Reynolds number and viscosity units

## Inspect a release

Use [Newtonian and apparent viscosity](M8_VISCOSITY_INTERPRETATION.md) to document a reference law and interpret its rate and temperature limits. A rate-dependent law blocks constant-viscosity Reynolds and drag estimates.

The [sphere drag comparison](M8_SPHERE_DRAG.md) below this check uses the same speed and Reynolds range. Its two steady force magnitudes are model comparisons only.

Use **Start VibraSense Dev.bat**. In Advanced, open a saved trial from History, replay it and open the preprocessing review. Expand **Compare methods and assumptions** and find **Sphere Reynolds number**. The quick and refined views use the same inputs. Download the ZIP for the full calculation under `fluid_consistency` in `manifest.json`. The raw file and its original sample order are preserved.

For a known standard, enter its independent dynamic viscosity in cP and the reference source. Enter density and its uncertainty in kg/m³ at the sample temperature. To support Reynolds number, use a measured sphere setup and an approved signed ruler for that run. In Calibration hub, register the experiment with the matching fluid and source, batch, reference temperature and viscosity uncertainty. A diagnostic registration suffices. Reopen the review after registration or a change in ruler approval.

The standard supplies the input viscosity. It does not turn the recorded motion into a viscosity measurement. An eligible empirical sample report can also supply a unit check, with its revision and indicative error. A direct magnetic trial lacks signed speed, so its Reynolds number stays withheld. No speed is borrowed from another trial. No blind truth, twin default, magnetic amplitude or fitted damping coefficient enters this calculation.

## Equations and units

The [forward kernel](../engines/mathlab/forward.py) evaluates instantaneous sphere Reynolds number with twice the sphere radius and absolute velocity. The [review](../app/fluid_consistency.py) uses the same dimensionless expression at one observed speed scale. It assumes an otherwise stationary fluid, constant Newtonian viscosity and a common temperature. The result characterizes this motion. It cannot select a drag law, predict wall corrections or establish viscosity for a shear-dependent fluid.

| Quantity | Calculation |
|---|---|
| Sphere diameter D | Measured diameter in mm divided by 1,000. Check against twice the saved radius in m. |
| Dynamic viscosity μ | 1 cP = 0.001 Pa·s |
| Kinematic viscosity ν | ν = μ / ρ in m²/s with ρ in kg/m³. 1 cSt = 0.000001 m²/s. |
| Conversions | ν in cSt = 1,000 × μ in cP / ρ. Conversely μ in cP = ν in cSt × ρ / 1,000. |
| Reynolds number | Re = ρ U D / μ = U D / ν. U in m/s and D in m. |

For example, 9 cP at 900 kg/m³ corresponds to 0.009 Pa·s, 10 cSt and 0.00001 m²/s. A speed of 0.1 m/s with a 20 mm sphere gives Re = 200.

## Evidence and refusals

- Only complete accepted physical trials with verified source checksums and uninterrupted original samples are eligible. Repairs, timing breaks, unreliable rows and impulse replacements block the check. Historical and simulated inputs retain their earlier diagnostics.
- For known fluids the review reads only the matching campaign and trial records. It verifies record identities, origin, setup, trial, raw hash, reference, density, quality and temperature. The existing campaign accepts a probe mean within 0.5 °C of the standard. The recorded temperature pair must agree with the sample temperature. No temperature correction is applied. The operator must verify that reference properties apply over this interval.
- For an empirical estimate, the existing accepted sample and recovery checks must support both viscosities for that density. Inconsistent values are withheld. The dynamic input, independent density and their respective uncertainties must be positive and resolved.
- Reynolds number also needs rechecked signed displacement, measured equilibrium, a recorded release, matching ruler and geometry, and at least 100 post-release samples. The measured excursion with ruler uncertainty must fit the setup travel. The source clock must stay within the preprocessing limits and within 10% of median spacing.
- [Ruler speed](../app/science.py) is the 99th percentile of absolute velocity from a cubic Savitzky–Golay derivative on displacement in metres. Recompute and verify the saved full-record value first. For U, use only rows from the release to the exclusive stop, with a 21-sample window and median sample spacing. Discard ten edge samples at either end so no derivative window crosses the release. The full-record value is shown separately. U represents filtered motion over that interval. Instantaneous maxima can be larger.

## Sensitivity

Repeat the derivative with 17, 21 and 25 samples. For each window multiply the sum of absolute derivative weights by the ruler uncertainty in metres. This tests the effect of perturbing each position by that amount. Use the lowest and highest resulting speed endpoints. Withhold Re if any lower endpoint reaches zero. The ZIP records widths, individual speeds, sensitivities, median time step and maximum fractional spacing deviation.

Compute the low ν with low μ and high ρ, and reverse those choices for high ν. Compute low Re with low speed, diameter and density and high dynamic viscosity. Reverse all four choices for high Re. Each input is varied once. Density is shared between μ/ρ and the Reynolds calculation. The ranges are sensitivity checks without a confidence level. They exclude timing calibration error, temperature dependence, fluid motion, velocity bias from filtering and model discrepancy. Independent physical validation remains pending.
