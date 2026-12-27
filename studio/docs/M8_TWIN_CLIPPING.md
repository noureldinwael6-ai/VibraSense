# Simulate magnetic clipping

1. In **Start VibraSense Dev.bat → Simulation studio → Scientific digital twin**, expand **Magnetic field and sensor limits**.
2. Enter an effective **Moment** in A·m² and a positive **Axis limit** in µT. Select **Simulate sensor clipping**. The option defaults to off. Clearing either required input turns it off.
3. Choose **Run simulation**, then **Plot → Clipped sensor XYZ (synthetic µT)**. Compare with **Predicted magnetic XYZ (µT)** to see the nominal values. Dashed lines mark the two limits. Missing samples leave breaks in the trace.
4. Check the separate base and comparison counts under the plot. A row counts once if any axis reaches a limit. The number beyond the limit counts rows where the numerical value changed. A sample exactly at either limit is flagged even though its value stays the same.

For a small synthetic example use the centred illustrative setup, a moment of 0.01 A·m², a limit of 15 µT and [sensor X drift](M8_TWIN_DRIFT.md) of +10 µT/s. At 1.5 seconds X reaches +15 µT. At 2 seconds the uncapped X input is +20 µT and the clipped output is +15 µT. Set a negative rate to reach the opposite limit.

## What the trace represents

Each sensor axis starts from the nominal magnetic model in µT, including the transformed background and sensor bias. Add that axis's elapsed drift and cap the result between the negative and positive limits. Normalized noise, common offset and spikes remain on their separate normalized channel. They have no assumed transfer into µT. The model has no hardware-specific quantization or recovery behavior.

The original field, drift and `sensor_valid` columns retain their meanings. A clipped value may be visible while `sensor_valid` is zero. Clipping cannot restore an invalid sample, alter a [bank comparison](M8_TWIN_BANK.md), or qualify a measurement. The display is synthetic and does not configure the sensor.

## Files and numerical output

Active scenarios use `M8.6B-clipping-1` and `magnetic.clipping=true` in the configuration. **Config JSON** records the limit and separate counts per run and per axis. A missing comparison has no count. With clipping off, the previous scenario and column formats remain unchanged.

**Trajectory CSV** appends six columns after all existing outputs.

| Columns | Meaning |
|---|---|
| `Bx_clipped_uT`, `By_clipped_uT`, `Bz_clipped_uT` | Capped X, Y and Z in µT. |
| `Bx_limit_state`, `By_limit_state`, `Bz_limit_state` | −1 at or below the negative limit, 0 strictly inside, +1 at or above the positive limit. |

Missing samples retain their timestamps. All six added cells are blank in CSV and null in the result JSON. They contribute to the missing count only. The [trajectory interface](M8_TWIN_OBSERVATION.md) supplies `clipped_xyz_ut` and `clip_state_xyz` as masked arrays plus `clip_summary`. Use `faults=False` for the clean prediction.
