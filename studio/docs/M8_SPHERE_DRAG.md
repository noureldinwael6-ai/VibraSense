# Sphere drag comparison

The [vessel confinement check](M8_CONFINEMENT.md) reports measured geometry and a separate conditional sidewall comparison. It leaves these isolated sphere magnitudes unchanged.

In **Start VibraSense Dev.bat**, open Advanced → History → a saved trial → replay → preprocessing. Expand **Compare methods and assumptions**. **Sphere drag comparison** follows the [Reynolds number and viscosity check](M8_FLUID_CONSISTENCY.md). The same inputs and results appear in quick review, refined review and the downloaded ZIP.

The comparison asks how much the force on an isolated sphere moving steadily at the reviewed speed would change under two models. It assumes an otherwise still Newtonian fluid. It does not measure drag, estimate viscosity or select a force law for the oscillating assembly. The reference value remains visible for scale even if the Stokes screens fail.

## Steady magnitudes

The [review](../app/sphere_drag.py) uses the [forward kernel](../engines/mathlab/forward.py) at the characteristic speed U. The inputs are speed in m/s, sphere diameter D in m, density ρ in kg/m³ and dynamic viscosity μ in Pa·s. The software converts the measured diameter from mm and the supported viscosity from cP. Re = ρ U D / μ.

| Display | Calculation and limits |
|---|---|
| Stokes reference | Magnitude 3π μ D U in N. This is the low-Re baseline for comparison. |
| Schiller–Naumann | Multiply the reference by 1 + 0.15 Re^0.687. The full reviewed range must be positive and at most 1,000. |
| Ambiguous | If the sensitivity range includes values on both sides of the supported branch, withhold both magnitudes and the factor. |
| Withheld | Missing or inconsistent physical evidence blocks the comparison. If the entire range exceeds 1,000, the [twin](../app/twin.py) uses a separate high-Re approximation. The trial review does not extrapolate to it. |

The two forces exclude the rod, walls, end effects, fluid history and mechanical losses. No change is made to the forward simulation. The finite-Re result describes the steady comparison only, including when the observed motion fails the local unsteadiness screen.

## Interpreting the two Stokes screens

The review uses the two strict numerical limits in [M2 mechanics](../app/m2/registry.py). The local checks require both Re < 0.1 and α < 0.1 across their entire sensitivity ranges. These are project screening thresholds. They cannot qualify a trial for M2 inversion.

- Re uses the reviewed 99th percentile of filtered absolute signed ruler speed during free motion. This statistic can miss peaks.
- The unsteady parameter is α = (D / 2) √(ω ρ / μ). The [signed ruler fit](../app/linear_damping.py) supplies the observed damped angular frequency ω = π / half-period, in rad/s. The review requires one supported interval within the same release, setup and ruler revision. Its row range is shown separately from the speed interval. Contradictory fits, multiple resolved intervals or missing timing leave α unresolved. No magnetic frequency or nominal spring frequency fills that gap.
- A range reaching a strict threshold from below is ambiguous. A lower endpoint at or above the threshold rules out the local approximation. Even two passing screens do not establish quasi-steady behavior through reversals or negligible history, wall and attachment effects.

## Sensitivity and evidence

The calculation rechecks the nominal Re and both endpoints against the [input evidence](M8_FLUID_CONSISTENCY.md). The factor increases with Re. For α, the lower endpoint uses the longest half-period, lowest diameter and density, and highest viscosity. The upper endpoint reverses these choices.

Force and Re require different input combinations. Expanding the finite-Re magnitude gives a linear term in μ and a correction proportional to μ^0.313. Both increase with viscosity at fixed speed, diameter and density. Therefore both magnitudes use low inputs together for the minimum and high inputs together for the maximum. The code recomputes the correction at each force endpoint. Multiplying independent minima of the reference and factor would use incompatible viscosities. [Tests](../tests/test_m8_sphere_drag.py) compare against all sixteen endpoint combinations using projected area and drag coefficient.

The ZIP manifest stores `sphere_drag` with its version, limits, source identifiers, rows, decisions, steady comparisons and timing evidence. `fluid_consistency` retains the physical inputs and their sources. `linear_damping` retains the signed interval and half-period sensitivity. The review key covers these sections. Ranges describe input sensitivity only. Model error and physical accuracy remain unverified.
