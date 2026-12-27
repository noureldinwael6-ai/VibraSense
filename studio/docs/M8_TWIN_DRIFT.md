# Simulate linear sensor drift

Open **Start VibraSense Dev.bat → Simulation studio → Scientific digital twin**. Expand **Magnetic field and sensor limits**. Under **Synthetic sensor drift**, enter signed rates for sensor X, Y and Z. All three are zero by default.

- With the moment blank, a rate of 0.01 adds 1% of the clean release contrast per second. For example, enter X = 0.01 and Y = −0.03. At two seconds the normalized change is (+0.02, −0.06, 0).
- With an effective magnetic moment, enter rates in µT/s. The controls keep independent values for each unit system. Only the visible set is active and saved. Check the displayed units after changing the moment.
- Select **Run simulation** and choose **Sensor drift (synthetic XYZ)** under **Plot** to see the applied change. The line continues across missing samples because it represents the simulated input. Choose **Normalized magnetic XYZ** to see the resulting signal with invalid samples excluded. The nominal field and position plot stay clean.

## Interpret the results

For each sensor axis, drift equals the signed rate times `time_s − time_s[0]`. The first change is zero, including when the path starts at a nonzero timestamp. Direction is in the sensor frame after rotation. The rate is deterministic and consumes no random numbers. Existing seeded noise, offsets, spikes and missing intervals retain their original sequence. Motion and viscosity perturbations are unchanged.

In µT mode the additive change is divided by clean release contrast before entering the normalized signal. The individual drifted field components used for the range test are the nominal components plus the µT changes. A sample at or beyond either signed limit fails. The separate static field check describes the nominal full stroke. Drift counts describe only sampled instants. With no limit, range is unchecked. The combined validity mask never restores a missing, out-of-range or reference-free sample.

[Bank comparisons](M8_TWIN_BANK.md) use the disturbed synthetic target at valid times and clean bank projections. The planner, recorded overlay, calibrations and trial decisions are unchanged. A linear ramp is a synthetic stress test. It provides no measured drift rate or physical correction.

## Save or reproduce a run

**Config JSON** with active drift uses `M8.6B-drift-1`. It includes the selected rate vector, end change, elapsed time and separate base and comparison counts at or beyond the limit. A null count means unchecked or unavailable. The CSV preserves existing column positions and appends `Bx_drift_normalized`, `By_drift_normalized` and `Bz_drift_normalized`, or the corresponding `_uT` columns. If a limit is set, `drift_in_range` describes the drifted field alone. Use `sensor_valid` for the combined decision. The original `B*_model_uT` columns stay nominal.

With rates omitted or zero the existing M8.3B structure is retained. Loading an older scenario clears the drift settings. Use the development launcher to open a scenario saved with drift.

For [existing motion](M8_TWIN_OBSERVATION.md), supply the original times in seconds and displacement in millimetres.

```python
from app import twin

view = twin.observe_trajectory(
    [4.0, 4.11, 4.25], [12.0, 0.0, -8.0],
    dict(magnetic=dict(moment_am2=0.02, drift_ut_per_s=[0.5, -1.0, 0.0])),
)
print(view["drift_xyz"][-1])  # [0.125, -0.25, 0] µT
```

Use `drift_normalized_per_s` without a moment. A rate requires exactly three finite real components in the applicable units. The input bound of ±10⁹ is a numerical guard only. The legacy `twin.sensor` call assumes uniform spacing at the configured sample rate. Use `faults=False` to bypass drift and the existing synthetic faults.
