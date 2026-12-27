# Synthetic hand movement before release

Open **Start VibraSense Dev.bat → Simulation studio → Open scientific digital twin**. Under **Magnetic field and sensor limits**, find **Synthetic hand movement before release**. Try a **signed shift** of −3 mm, **movement time** of 0.5 s and **final hold** of 0.25 s. Run the simulation and download the CSV.

The hand lifts the assembly from the positive hold, reaches its highest point half a second before release and returns to the hold with 0.25 s remaining. With a 12 mm release stroke, the position goes from 12 mm to 9 mm and back. The movement never changes the release time. Set the shift to zero to omit the entire preparation segment.

## Timing and clearance

This scenario uses the two-second history in the default [recording plan](M8_RELEASE.md) as a simulation convention. Time zero belongs to the first free-motion sample. Negative times represent the preparation interval. The synthetic release is known by construction. Recorded operator marks and detection results remain independent.

| Magnetic setting | Interpretation |
| --- | --- |
| `hand_peak_mm` | Signed axial shift from the positive hold, down positive, up negative. Default 0 mm. The input range is ±45 mm, further restricted by geometry. |
| `hand_duration_s` | Entire outward and return movement. Default 0.4 s. Allow at least four sample intervals. |
| `hand_lead_s` | Final time at the original hold before release. Default 0.5 s. Zero permits the return to finish at release. |

Movement and final hold must fit in two seconds. Let `A` be the signed shift, `D` the duration and `L` the final hold. The grip follows a single raised cosine between `−(D + L)` and `−L` seconds.

```text
u = clamp((−t − L) / D, 0, 1)
shift_mm = A × (1 − cos(2πu)) / 2
x_mm = positive_hold_mm + shift_mm
```

The prescribed shift and its velocity vanish at both ends. The twin checks the entire interval between the hold and peak against the signed travel limits and the magnetic source envelope, including extrema between samples. The closest distance is computed from the sensor offset and the nearest axial point in the interval. Geometry from a saved setup remains locked. The requested peak and the largest sampled shift can differ.

## Reading the results

- The summary compares the moving grip with a steady hold under identical simulated sensor faults. The peak normalized change is the largest norm of the XYZ difference among moving samples valid in both traces. If none qualify, the difference is unavailable.
- The CSV begins with one shared `pre_release` segment from −2 s to one sample before zero. Use it before either `base` or `comparison`. `x_mm` is signed position from equilibrium, `hand_shift_mm` is the additional movement, and `hand_distance_mm` is the magnet-to-sensor distance. Empty force, velocity and other mechanical cells indicate that the hold has no free-dynamics solution. Hand-specific cells are blank during free motion.
- Read `sensor_valid` before using normalized XYZ. Nominal µT requires a supplied moment. [Drift](M8_TWIN_DRIFT.md) uses elapsed time relative to release, so a positive drift rate produces a negative contribution before release. The hold has a separate deterministic noise and spike sequence and its own gap interval. [Clipped values and limit states](M8_TWIN_CLIPPING.md) remain blank across missing readings.
- The assembly stays on axis in its configured pose while held. [Lateral movement](M8_TWIN_LATERAL.md) and [rotation](M8_TWIN_ORIENTATION.md) start at release. Their columns are blank in the hold. Post-release plots, mechanics, sensor masks, sensitivity and archived replay remain unchanged.
- Scenario JSON version `M8.6B-hand-1` includes settings in `config.magnetic` and the summary in `magnetic.hand`. Restore and rerun to recompute. The job result carries separate `pre_release.columns` and `pre_release.series`. With zero shift the previous scenario format is preserved.

## Scope

The hand supplies the motion directly. The model omits grip forces, residual fluid motion from handling and any change to initial release conditions. Position inference and bank fitting exclude the preparation interval. Existing checks and stroke rankings apply only to the free trajectory, with their existing geometry and motion restrictions. No hand simulation is added to a recorded trace or calibration record. [Verification](../../VALIDATION.md) covers offline software behavior only.
