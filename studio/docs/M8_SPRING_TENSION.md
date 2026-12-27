# Spring extension and tension

Use **Start VibraSense Dev.bat**. In Advanced, open **History**, replay a saved trial and open preprocessing. Expand **Compare methods and assumptions** and find **Spring extension and tension** below the [buoyancy review](M8_BUOYANCY.md).

## Read the result

The review tests a constant-stiffness tension spring with zero preload. It shows the predicted static extension, then the minimum and maximum signed tension demand and their original row numbers. The full recording includes the hold. The second calculation begins at release. A high upward hold can therefore fail the check even when every sample after release is consistent with positive tension.

- **Conditional** means the model requires positive tension throughout the input ranges at every sampled row.
- **Ambiguous** means at least one row could reach zero and none requires a nonpositive load over its entire range.
- **Conflict** means at least one row requires zero or negative tension even at the highest evaluated demand. Negative values retain the signed model discrepancy. A tension-only spring cannot supply compression.
- **Withheld** means the evidence cannot support this comparison. Inspect the static balance, the signed ruler, the clearance check and the measured spring record.

These decisions concern the sampled positions only. The instrument has no independent force reading in this comparison. Motion between samples, preload, nonlinearity and buoyancy of immersed attachments can change the interpretation. The screen does not certify continuous tension.

## Inputs and units

The [saved setup](../app/m3/repository.py) fits force against extension separately during loading and unloading. The mean slope gives k in N/m. The stiffness uncertainty combines half the slope difference with the larger fit standard error in quadrature. The review checks the stored k and uncertainty against both fits. It accepts an explicitly recorded zero uncertainty on exact data and refuses missing uncertainty or a range reaching zero.

The extension span common to both measured branches is shown in mm. The review counts rows where any part of the modeled extension range goes outside that span and checks static extension separately. A flagged prediction is an extrapolation under the assumed zero-preload model. Fit intercepts refer to the added calibration loads. They do not establish preload or the unloaded spring length. Use a common extension origin for interpreting this span. The branch summaries, including intercepts, remain available in the ZIP.

The [signed travel check](M8_CONFINEMENT.md) requires a matching approved ruler, measured equilibrium and uninterrupted original observations. Let x be the signed position minus the measured equilibrium reading, in mm, positive down. The equilibrium reading is preserved separately. Let F₀ be the positive [sphere-only downward load](M8_BUOYANCY.md) in N. Added inertia does not enter F₀.

| Linear model quantity | Calculation |
|---|---|
| Predicted static extension e₀ from the modeled unloaded length | 1,000 F₀ / k in mm |
| Predicted extension at a sampled position | e₀ + x in mm |
| Signed tension demand T | F₀ + k x / 1,000 in N |

The [twin](../app/twin.py) uses the same static expression. Its restoring force around the immersed equilibrium has the opposite sign to the change in tension. The [review](../app/spring_tension.py) never replaces the measured equilibrium with the calculated static extension.

For a supported cubic fit, see [restoring force around measured equilibrium](M8_RESTORING_FORCE.md). Keep that local response separate from the absolute tension demand here.

## Sensitivity and traceability

The smallest static extension pairs the lowest F₀ with the highest k. Reverse the choices for the maximum. Position and equilibrium can each shift by one ruler uncertainty, so the calculation varies x by twice that uncertainty. It evaluates all endpoint products of k and x before adding the load endpoints. This keeps the stiffness shared between static extension and tension and handles both directions of motion. The ranges describe input sensitivity only.

Quick and refined review share the same result. In the downloaded ZIP, `manifest.json → spring_tension` contains the setup and ruler identifiers, model inputs, calibration span, row counts and extrema. When inputs support the calculation, `processed.csv` adds `spring_extension_mm` and `spring_demand_N` with corresponding `low` and `high` columns. They retain the original row order, including diagnostic negative values. Withheld calculations omit these six columns. The original `raw.csv` remains byte-for-byte unchanged.
