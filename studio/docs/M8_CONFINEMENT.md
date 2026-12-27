# Vessel confinement and end clearances

The [buoyancy and added mass check](M8_BUOYANCY.md) uses resolved immersion and travel from this review together with measured mass and independent density.

Use **Start VibraSense Dev.bat**. In Advanced open **History**, replay a saved trial and open preprocessing. Expand **Compare methods and assumptions**. **Vessel confinement** follows the [isolated sphere comparison](M8_SPHERE_DRAG.md). The same check appears in quick review, refined review and the ZIP under `manifest.json → confinement`.

### Read the minimum gaps

The [measured apparatus](M8_GEOMETRY.md) supplies the sphere diameter D, inside vessel diameter V, fill depth H and immersion h of the sphere centre at rest. All lengths below are in mm. The [signed ruler](M8_RULER.md) supplies x, positive down, after subtracting its observed equilibrium reading. The inside base defines the bottom. Outside glass thickness and sensor position have no part in the liquid gaps.

The full recording includes the hold. The second calculation starts at the recorded release. Each minimum uses the first original row attaining the extremum. The review includes an intact final 50-row rest candidate if present and keeps the measured equilibrium unchanged. Sampling can miss motion between rows.

| Quantity | Calculation | Sensitivity |
|---|---|---|
| Diameter ratio λ | D / V | (D − u)/(V + u) to (D + u)/(V − u) |
| Sidewall gap, centered path | (V − D)/2 | ±u |
| Minimum sphere to free surface | h + min(x) − D/2 | ±(1.5u + 2s) |
| Minimum sphere to inside bottom | H − h − max(x) − D/2 | ±(2.5u + 2s) |

Here u is the saved length uncertainty per dimension and s is the signed ruler uncertainty. The ranges allow simultaneous endpoint shifts. Position and equilibrium each contribute one ruler uncertainty. They are sensitivity checks without a confidence level. Lateral displacement is unknown. The horizontal sensor offset is independent of the sphere axis.

The remaining assembly travel uses the smaller of the measured upper limit plus min(x) and the lower limit minus max(x). The [placement calculation](../app/geometry.py) already includes its length margin and checks attachment clearances. Only the ruler contribution is added to this travel screen. A range reaching zero is ambiguous. A nonpositive upper endpoint indicates a conflict. Both decisions preserve the signed gaps and block the model factor. These diagnostics cannot establish contact or safe travel.

### Interpret the sidewall factor

- The strict λ < 0.02 check is the diameter-ratio portion of [M2's isolation screen](../app/m2/registry.py). Passing this one check does not qualify a measurement or establish negligible end effects.
- For the centered long-tube comparison, the whole ratio range must fit the [twin domain](../app/twin.py) through 0.48. The [forward kernel](../engines/mathlab/forward.py) uses W = 1 / (1 − 2.1044λ + 2.0888λ³ − 0.948λ⁵). The review evaluates this increasing function at the nominal ratio and both endpoints. It withholds any range exceeding 0.48 without clipping.
- W is available only for resolved travel and matching [fluid](M8_FLUID_CONSISTENCY.md) and [drag](M8_SPHERE_DRAG.md) evidence with both local Stokes screens below their limits. It describes an ideal steady creeping-flow comparison. The trial review never multiplies the measured response, steady benchmarks or viscosity by W.
- The free surface and solid base are distinct boundaries. Neither their distances nor the twin's wall setting establish a validated force correction for the ends of this oscillating vessel. No end multiplier is assigned.

### Evidence requirements

The [review](../app/confinement.py) requires an accepted, complete buffered trial with matching saved input hashes, checked geometry and ruler revision, measured equilibrium, recorded release and continuous original motion. Missing inputs, axis or unit conflicts, repaired or unreliable rows, timing gaps and stale rulers withhold the calculation. Missing fluid evidence alone still permits geometric clearances. The manifest binds the geometry, ruler revision, extrema rows, limits and decisions to the review ID. Downloaded `raw.csv` retains its original bytes.
