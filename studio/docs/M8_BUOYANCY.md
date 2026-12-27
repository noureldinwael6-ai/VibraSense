# Buoyancy and added mass

The [spring extension and tension check](M8_SPRING_TENSION.md) combines the static load with measured stiffness and signed travel. It leaves the inertia comparison unchanged.

Use **Start VibraSense Dev.bat**. In Advanced, open **History**, replay a saved trial and open preprocessing. Expand **Compare methods and assumptions**. **Buoyancy and added mass** follows the [vessel clearance check](M8_CONFINEMENT.md). Quick review, refined review and the ZIP share one calculation. In the ZIP, see `manifest.json → buoyancy`.

### What the numbers mean

The [review](../app/buoyancy.py) follows the [twin's static balance](../app/twin.py) and [forward model](../engines/mathlab/forward.py). The measured moving mass m belongs to the assembly. The model uses this mass for both weight and dry inertia. Check that the entered mass represents the suspended assembly before interpreting the load. A mass inferred from oscillations alone cannot establish the weight.

Only the immersed sphere contributes modeled fluid displacement. Other immersed parts may displace additional liquid. A positive result therefore cannot establish the actual spring tension. Forces use the setup's positive-down axis and g = 9.80665 m/s².

| Quantity | Calculation in SI units |
|---|---|
| Sphere volume V | π D³ / 6 with measured diameter D converted from mm to m |
| Displaced fluid mass mᵈ | ρ V in kg, with independent sample density ρ in kg/m³ |
| Assembly weight | +m g in N with m converted from g to kg |
| Sphere buoyancy | −mᵈ g in N, directed upward |
| Static load on the spring | (m − mᵈ) g in N under the sphere-only assumption |
| Ideal added mass | 0.5 mᵈ in kg for the isolated sphere reference |
| Reference effective inertia | m + 0.5 mᵈ in kg at the default twin setting |

Buoyancy changes static load. The added mass changes the model's resistance to acceleration. The two terms must not be interchanged. The review leaves the measured equilibrium, drag results and existing damping fits unchanged.

### When a value is shown

- The trial must have accepted physical evidence, verified input hashes, a rechecked signed ruler and [resolved clearances](M8_CONFINEMENT.md) across the entire recording. Geometry, mass, sample, release and ruler must agree. No dry control or simulated reference qualifies.
- Enter independent density and uncertainty in kg/m³ for the liquid at the recorded temperature. The software checks the probe pair and uses its mean. It assumes the entered density applies at that temperature. It makes no temperature correction. [Viscosity](M8_FLUID_CONSISTENCY.md) is unnecessary for these calculations.
- If the static load range crosses or touches zero, positive tension is unresolved. If the upper endpoint is nonpositive, the trial conflicts with the hanging tension-spring model. Both cases preserve the static results and withhold added inertia.
- The ideal inertia comparison also requires a sphere-to-vessel diameter ratio no higher than 0.48 over the entire sensitivity range, matching the twin's geometry domain. Even within this domain, confinement, attachments, end effects and fluid history can change the actual inertia. The isolated coefficient is a reference assumption, never a fitted correction.

### Sensitivity and timing

The ZIP stores nominal values and endpoint ranges in SI units. The screen uses grams for small masses. Vary diameter, density and moving mass by their saved uncertainties. Recompute volume at each diameter endpoint. The smallest displaced mass uses the smallest density and diameter together. The smallest static load pairs the smallest assembly mass with the largest displaced mass. For effective inertia pair the two smallest masses together. Reverse these choices for the upper endpoints.

The fixed-coefficient range uses 0.5 throughout. A separate sensitivity check varies the twin's added-mass scale from 0 to 2, equivalent to coefficients from 0 to 1. Including the mass input ranges, this spans the lowest moving mass through the highest moving mass plus the highest displaced mass. Neither range is a confidence interval.

When one matching [linear ruler fit](../app/linear_damping.py) resolves an implied inertia, compare its sensitivity range with the fixed-coefficient reference. Disjoint ranges flag model disagreement. Overlap cannot validate a physical coefficient. Missing or contradictory fits leave the timing comparison unresolved. No result is pooled, added to an already fitted inertia or converted to viscosity.
