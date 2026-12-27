# Reuse a mechanical trajectory for magnetic XYZ

[Compare a buffered waveform](M8_TWIN_WAVEFORM.md) against the normalized base XYZ response at the recorded times. The comparison preserves both masks and reports usable elapsed coverage.

[Synthetic release uncertainty](M8_TWIN_RELEASE.md) adds an optional window around simulated zero. CSV reports the bounds for every read attempt and separately for each usable signal. The supplied trajectory and all timestamps stay fixed.

[Synthetic missing conversions](M8_TWIN_CONVERSIONS.md) add a separate sensor output at the nominal or jittered read attempts. Stale attempts, failed updates and gaps retain their timestamps and have blank conversion values.

[Synthetic timing jitter](M8_TWIN_JITTER.md) optionally adds a separate acquisition clock. The original trajectory stays intact. The twin evaluates the field at shifted times using interpolated free positions and the analytic hand hold.

[Synthetic hand movement](M8_TWIN_HAND.md) adds an optional prescribed excursion in a separate two-second hold. The twin exports that segment once before the free trajectories. Supplied trajectories and archived replay remain unchanged.

[Synthetic magnet rotation](M8_TWIN_ORIENTATION.md) adds a separate field and validity mask on the axial or lateral path. A fixed-pose reference is retained for comparison. The twin withholds position and bank conclusions during rotation.

[Synthetic lateral motion](M8_TWIN_LATERAL.md) optionally adds a separate off-axis field and validity mask after the axial columns. The field screen and plots remain axial references. The twin withholds inverse and bank conclusions during lateral motion.

[Simulated clipping](M8_TWIN_CLIPPING.md) optionally adds a separate sensor output for a specified moment and axis limit. Its six CSV columns follow any drift columns. The original output is preserved when clipping is off.

[Linear sensor drift](M8_TWIN_DRIFT.md) is optional. With drift enabled, the time grid determines the additive change and exports include the additional drift columns. The original schema below applies with drift off.

See [virtual bank compatibility](M8_TWIN_BANK.md) for the verified signed motion format, profile checks and exclusions.

In **Start VibraSense Dev.bat → Simulation studio → Scientific digital twin**, run an illustrative bottom-mounted scenario. Change only the radial offset, sensing depth or sensor angle and run it again. With unchanged dynamics the twin reuses the motion in memory and computes the field at the new placement. Compare the trajectory CSV files. Time, displacement, velocity, forces and other mechanical columns stay the same. A rotation of a perfectly centred axial field about its own axis can leave the XYZ values unchanged too.

A measured setup retains its saved placement. Select another measured setup or use illustrative geometry to explore a different mount. A hardware change still requires independent verification. The output is a synthetic point-dipole prediction. It cannot qualify an instrument, a ruler or a fluid reference.

## Coordinates and units

Use the [setup convention](M8_GEOMETRY.md) and the [dipole and rotation model](M8_VECTOR_FIELD.md). All lengths below are in millimetres.

- The sphere centre at equilibrium is zero. Displacement `x` and magnet centre offset are positive downward. For a bottom sensor the axial separation at rest is `h = fill − immersion + bottom thickness + depth below the outer base − magnet offset`.
- The signed downward gap is `h − x`. The distance is `hypot(radial offset, h − x)`. Moving down brings the magnet closer to the bottom sensor. World Z points up, so the magnet-to-sensor vector in metres is `(radial offset, 0, x − h) / 1000`.
- World X points toward the radial offset. The sensor angle runs from its +X toward +Y. Pole and sensor +Z directions are independent. Tilt, azimuth, roll and pitch use the existing right-handed rotation conventions. The background is specified in world axes and the bias in sensor axes.
- Normalized XYZ references rest and the positive release. Check `sensor_valid` before using it. Nominal µT needs an effective moment in A·m². Nominal XYZ includes the fixed field and bias before synthetic faults and retains predictions outside the selected sensor range.

## Reproject an existing path in Python

From the development environment with `studio` on `PYTHONPATH`, supply times in seconds and signed sphere displacements in millimetres. For a previous twin run these are columns 0 and 1 of `series` or `compare`. Do not use sensor counts or a normalized magnetic trace as displacement.

```python
from app import twin

view = twin.observe_trajectory(
    [0.0, 0.11, 0.25], [12.0, 0.0, -8.0],
    dict(sensor_mount="bottom", sensor_mm=6, angle=90,
         stroke_mm=12, magnetic=dict(moment_am2=0.02)),
    faults=False,
)
print(view["distance_mm"], view["nominal_xyz_ut"], view["sensor_valid"])
```

The call preserves the sample grid, copies the inputs and returns `time_s`, `x_mm`, `axial_gap_mm`, `distance_mm`, `normalized_xyz`, `sensor_valid` and `nominal_xyz_ut`. The last field is `None` without a moment. The path needs at least two finite points, strictly increasing time and support inside the specified stroke and travel. The solver stores positions in single-precision metres. One floating-point step at the release is allowed for rounding, with strict physical travel limits. The caller remains responsible for the mechanical provenance of an externally supplied path.

The original `twin.sensor` interface still accepts metres. The CSV column order and M8.3B scenario schema are unchanged. The JSON `magnetic` block records observation version `M8.6B-XYZ-1`, synthetic origin and false qualification. Any separate recording overlay keeps its own source and hash.

## Scope of reuse

The process retains up to six read-only mechanical arrays, enough for the primary and comparison runs, their coarser checks and both viscosity perturbations. The key uses all forward parameters, the drag law, duration, sample rate, integration stride and number of memory terms. Each reuse checks current clearance. Changes to the observation alone do not require fluid integration. Eviction or restarting Studio can require recalculation. The separate whole-scenario cache still handles exact repeats. Neither cache writes a simulation bank or a user calibration.
