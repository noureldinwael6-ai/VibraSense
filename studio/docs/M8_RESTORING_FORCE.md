# Restoring force around measured equilibrium

Use **Start VibraSense Dev.bat**. In Advanced, open **History**, replay a saved trial and open preprocessing. Expand **Compare methods and assumptions**. Find **Restoring force** below **Nonlinear inverse model**. If the quick review says **ready**, refine the review. The calculation reuses the selected cubic or joint fit. It never fits a new spring.

## Read the signed result

A resolved cubic term changes the spring energy law. The [mechanical friction comparison](M8_MECHANICAL_LOSS.md) keeps that evidence separate from its linear spring assumption.

At the most negative and most positive sampled displacements in each supported interval, the review gives the original row, the linear and cubic contributions, their total in newtons and the local tangent stiffness in N/m. Positive displacement points down. At positive displacement a restoring force points up and has a negative sign. A hardening spring stiffens as the magnitude of displacement increases. A softening spring loses stiffness. The displayed stiffness range covers the entire signed interval including uncertainty.

The [linear tension calculation](M8_SPRING_TENSION.md) assumes zero preload and needs a static load. This local [restoring model](../app/restoring_force.py) uses the recorded equilibrium and can be evaluated without a known density. Its zero is the immersed equilibrium. A zero restoring force there says nothing about the absolute tension or unloaded length. Check any slack or calibration warnings separately. The fitted curve cannot establish preload, prove continuous tension, calibrate a force sensor or qualify viscosity.

## Inputs and limits

The review requires verified original motion, measured loading and unloading stiffness, matching setup and ruler revision, measured equilibrium, [supported travel](M8_CONFINEMENT.md) and an accepted local [inverse comparison](../app/nonlinear_inverse.py). Each fit stays on its own post-release rows and clock interval. A linear fit alone cannot resolve a cubic coefficient. Repaired, discontinuous, unsupported and overlapping intervals do not supply force samples. Conflicting fits remain in the inverse comparison. Never apply a local coefficient to the hold or to other releases.

Use metres for displacement `x` after subtracting the ruler reading at equilibrium. Keep the inverse normalization `L = max |x|` fixed within each fit. With measured small-displacement stiffness `k` and fitted dimensionless fraction `h`, the [twin](../app/twin.py) sign convention gives the following quantities.

| Quantity | Expression | Unit |
|---|---|---|
| Cubic coefficient | k₃ = k h / L² | N/m³ |
| Linear contribution | −k x | N |
| Cubic contribution | −k₃ x³ | N |
| Total restoring force F | −k x (1 + h (x/L)²) | N |
| Tangent stiffness −dF/dx | k (1 + 3 h (x/L)²) | N/m |

Vary k across the measured stiffness sensitivity and h across its fitted sensitivity. Keep k shared between the two force terms. Allow one ruler uncertainty each for position and equilibrium. The signed interval therefore extends two ruler uncertainties beyond each sampled extreme. The minimum squared displacement is zero whenever this interval includes equilibrium. Otherwise it occurs at the nearer endpoint. Checking both squared extremes and all stiffness and fraction endpoints bounds the tangent throughout the interval. A nonpositive lower bound blocks predictions. The fraction must retain its sign and remain inside the inverse model bounds.

With positive tangent stiffness the force decreases continuously with x. Its bounds follow from the endpoint combinations of position, stiffness and fraction. These ranges express sensitivity to the stated inputs. They exclude model discrepancy and are not statistical confidence intervals.

## Download and provenance

In the reviewed ZIP, `manifest.json → restoring_force` records the status, reason and method version. Supported results include setup, ruler revision, stiffness, equilibrium and local ranges. Use `linear_run` and the original half-open row interval `[start, stop)` to match the corresponding `nonlinear_inverse` fit and its diagnostics.

Only conditional results add `restoring_linear_N`, `restoring_cubic_N`, `restoring_N` and `tangent_N_m` to `processed.csv`, with low and high columns for the total and tangent. Blanks preserve unsupported rows. The signed ruler, original `raw.csv`, selection and recovery decisions remain unchanged.
