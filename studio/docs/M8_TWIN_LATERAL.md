# Synthetic lateral motion in the magnetic twin

Open **Start VibraSense Dev.bat**, then open the twin and expand **Magnetic field and sensor limits**. Under **Synthetic lateral motion**, try **Peak X** 3 mm, **Peak Y** −4 mm and **Frequency** 2 Hz. Run the simulation. The magnetic summary shows a 5 mm combined peak, remaining vessel margin, closest sampled sensor distance, valid count and change from the axial field. Set both peaks to zero to restore the axial scenario. The default is zero motion.

## What changes

Only the simulated magnetic observation changes. The existing [signed mechanical trajectory](M8_TWIN_OBSERVATION.md) supplies axial displacement `x_mm`, positive downward from equilibrium. World +Z is up. World +X points toward the radial sensor offset. For a centered sensor, +X is the model's reference azimuth. +Y completes the right-handed frame. The sensor rotation is applied after the world field calculation.

For signed peaks `(A, B)` in mm and frequency `f` in Hz, the model uses elapsed time in seconds from the first timestamp. The motion traverses a straight line through the vessel axis.

```text
(ΔX, ΔY) = (A, B) sin(2π f (t − t₀))
r_mm = (sensor_mm − ΔX, −ΔY, x_mm − axial_mm)
```

Here `r_mm` points from the magnet to the sensor. The dipole calculation converts it to metres. At release, the magnet is on axis. The synthetic sensitivity test prescribes the lateral path independently of the fluid and spring. Magnet orientation, axial integration, reference pose, replay, force and energy diagnostics stay unchanged. The model does not predict lateral dynamics, wall effects from eccentric motion or the response of a physical assembly.

## Bounds and interpretation

- `magnetic.lateral_x_mm` and `lateral_y_mm` default to zero. The input range is ±300 mm per component. The combined amplitude `hypot(A, B)` must be strictly below radial clearance. The available radius accounts for the largest of the sphere, magnet and rod radii and twice the setup length uncertainty. The remaining radial margin contributes to the displayed minimum clearance.
- `lateral_hz` defaults to 1 Hz. Active motion requires a positive frequency strictly below half the sample rate. On a supplied time grid each interval must also be shorter than half a cycle. This sampling guard does not guarantee that the nonlinear field peaks are resolved.
- For all phases, project the sensor onto the lateral line segment between the two signed extremes. Combine this minimum horizontal distance with the minimum vertical gap across the full signed stroke. This conservative lower bound must exceed the magnet radius. Each actual sampled distance must also exceed it. The displayed closest sample may be farther away.
- The position screen, continuous range and slope checks, field profile and plots describe the fixed **axial reference**. A changing transverse position adds variables to the field. The axial separation test cannot establish a unique position for that path. The bank has axial profiles only. The twin withholds the inverse, bank losses and stroke rankings while motion is active.

## Results and reproducibility

The scenario version is `M8.6B-lateral-1` when enabled. JSON includes the input peaks and frequency, `magnetic.screen_scope`, clearance bounds, and separate base and comparison summaries under `magnetic.lateral`. Peak change is the largest Euclidean norm of the difference between normalized XYZ vectors on jointly valid rows. It is unavailable if no pair is valid. Each run retains the original axial columns, then appends the following CSV values.

| Columns | Interpretation |
| --- | --- |
| `lateral_x_mm`, `lateral_y_mm`, `lateral_distance_mm` | Signed world displacements and sampled magnet-to-sensor distance |
| `lateral_Bx_normalized` and Y, Z | Sensor axes relative to the same axial rest and release contrast, with the same seeded noise, offset, spikes and drift |
| `lateral_Bx_model_uT` and Y, Z | Nominal sensor field with a supplied moment, including fixed world background and sensor bias |
| `lateral_Bx_clipped_uT` and Y, Z, matching `lateral_Bx_limit_state` and Y, Z | Optional [clipping](M8_TWIN_CLIPPING.md) after dimensional drift, missing cells blank |
| `lateral_sensor_valid` | Separate usability mask. Check before using the normalized trace. A missing reference, gap or failed range check vetoes a sample |
| `lateral_drift_in_range` | Present for dimensional [drift](M8_TWIN_DRIFT.md) with a limit. Both paths share the same drift vector. Passing this check cannot restore a nominally invalid row |

For an existing time series, call `twin.observe_trajectory(time_s, x_mm, data)` and read the nested `lateral` arrays. The top level and the legacy `sensor` function preserve the axial reference. With `faults=False` the prescribed path remains active while sensor faults, drift and clipping are omitted. A missing moment keeps the output relative. Zero peaks omit the new fields and preserve older scenario versions.

[Offline validation](../../VALIDATION.md) covers software behavior only. No acquisition, calibration, apparatus qualification or physical accuracy evidence is implied.
