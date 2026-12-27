# Synthetic magnet rotation in the magnetic twin

Open **Start VibraSense Dev.bat** and select **Simulation studio → Open scientific digital twin**. Expand **Magnetic field and sensor limits**. In **Synthetic magnet rotation**, choose **+Y**, enter **30°** and **1 Hz**, then run the simulation. With an initially upward pole, the first quarter-cycle turns it toward +X. The magnetic summary reports the largest normalized XYZ change across paired valid samples. Use **CSV** to inspect the signed angles and sensor vectors over time. Set the peak to **0°** to turn rotation off.

## Definition

The model prescribes motion of the magnetic dipole about its own center. The sensor stays fixed. Its attitude, world background, bias and sensor-frame drift keep their original definitions. The starting direction comes from the selected north pole, tilt and azimuth. The separate angle uncertainty bound still belongs to the fixed-pose field check.

| Magnetic input | Meaning |
| --- | --- |
| `orientation_axis` | Fixed world axis X, Y or Z. Default Y. +X points toward the radial sensor offset, +Z is up, and +Y completes the right-handed frame. |
| `orientation_peak_deg` | Signed first peak between −180° and +180°, inclusive. Default 0°. Positive angles follow the right-hand rule about the selected positive axis. |
| `orientation_hz` | Frequency in cycles per second. Default 1 Hz. Active motion requires a positive value below half the configured sample rate. Each actual interval must be shorter than half a cycle. |

Given time `t` in seconds and the first sample `t₀`, the model computes

```text
angle_deg(t) = orientation_peak_deg × sin(2π × orientation_hz × (t − t₀))
moment_world(t) = R_world_axis(angle_deg(t)) × initial_moment_world
```

The model rotates the configured dipole direction before evaluating the field at the sensor. Magnet strength is constant. Rotation about the dipole's own axis can therefore leave its field unchanged. A supplied effective moment enables µT. Otherwise the signal uses the original axial rest and release contrast. This sampling guard cannot guarantee that all peaks of a nonlinear field are resolved.

## Reading the output

The twin reuses the signed axial trajectory, including for the comparison fluid or drag law. With [lateral motion](M8_TWIN_LATERAL.md) active, rotation follows the displaced magnet. Three signals are then available in the same CSV.

| Column group | Position and orientation |
| --- | --- |
| Original columns | Axial, fixed orientation |
| `lateral_` | Prescribed world XY displacement, fixed orientation |
| `orientation_` | Same axial or displaced position, time-dependent orientation |

`orientation_angle_deg` records the signed rotation. `orientation_Bx_normalized` and the Y and Z columns use the original reference and the same seeded disturbances. Check `orientation_sensor_valid` before using these samples. Range checks use the rotating field independently. [Drift](M8_TWIN_DRIFT.md) acts in sensor coordinates and cannot restore an invalid sample.

With a moment, `orientation_Bx_model_uT` and its Y and Z counterparts give nominal values before sensor faults. When configured, `orientation_drift_in_range` flags the drifted range and the [clipped](M8_TWIN_CLIPPING.md) XYZ values and signed limit states use the same `orientation_` prefix. Missing clipped samples and states are blank in CSV.

The version `M8.6B-orientation-1` saves the parameters and `magnetic.orientation` summaries in JSON. Peak change is the largest Euclidean difference between normalized sensor vectors on jointly valid rows, compared with the **same path at fixed orientation**. No valid pair means no estimate. A zero peak omits the new fields and leaves the earlier version intact. In Python, `twin.observe_trajectory(...)` returns the new arrays under `orientation`. The rotation remains in effect with `faults=False`, which omits sensor faults.

## Limits

This prescribed motion adds no rotational dynamics, forces or torques. The axial plots, sensitivity, turning points and continuous field bounds remain fixed-pose references. Time-dependent orientation can change the field at a single axial position. The twin therefore withholds position inference, bank losses and stroke ranking when rotation is enabled. The [offline tests](../../VALIDATION.md) cover simulated observations only. Physical commissioning remains pending.
