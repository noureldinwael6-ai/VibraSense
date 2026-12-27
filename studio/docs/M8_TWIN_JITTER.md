# Synthetic timing jitter in the magnetic twin

Open **Start VibraSense Dev.bat → Simulation studio → Open scientific digital twin**. Expand **Magnetic field and sensor limits**. Under **Synthetic timing jitter**, set **Maximum shift** to 1,000 µs at 100 Hz. Run the simulation. The summary shows the shortest and longest intervals and the change in the measured signal predicted by the model. Download the CSV to compare the two clocks. Set the shift to zero to keep only the original timing.

## Which clock changes

The synthetic acquisition time represents an attempted magnetic read, following the [sensor timestamp convention](M8_SENSOR.md). Each interior attempt can move earlier or later. Every row retains its original timestamp and signed trajectory. The model adds no missing conversions, release uncertainty, serial delays or clock drift.

- `magnetic.jitter_us` is a whole number of microseconds. The default is zero. A positive bound must be strictly below half a nominal interval, so `2 × jitter_us × fs < 1,000,000`. The maximum at 100 Hz is 4,999 µs. The controls show the limit for the selected sample rate.
- The twin draws independent integer offsets uniformly from the inclusive range ±bound with NumPy PCG64. **Noise and timing seed** selects the run. The free trajectory uses `[seed, 2]` and the optional hold uses `[seed, 3]`. The comparison trajectory uses the same offsets as the base. Sensor noise, spikes and gaps keep their own existing sequences.
- `jitter_time_s = time_s + jitter_offset_us / 1,000,000`. The recording start, release and last free sample stay fixed. A [hand hold](M8_TWIN_HAND.md) starts at −2 s and has its own shifted samples up to release. The last hold interval ends at zero. The release sample appears once on each free trajectory.
- For `twin.observe_trajectory` the first supplied timestamp is the fixed reference and the final timestamp is fixed too. Supply at least three samples with a microsecond-resolvable clock and a bound below half the shortest interval. Use relative seconds for very large absolute clocks. The returned `jitter` arrays are separate from the original observations. With `faults=False` the secondary clock is omitted.

## How the field is evaluated

The twin interpolates the cached signed axial positions linearly at the new times and evaluates the dipole there. The hand excursion uses its analytic raised cosine. The simulation evaluates [lateral displacement](M8_TWIN_LATERAL.md), [magnet rotation](M8_TWIN_ORIENTATION.md) and [sensor drift](M8_TWIN_DRIFT.md) at the shifted instants. Each interval still has to be shorter than half a cycle of any active lateral or angular motion. If a long interval fails this check, reduce jitter or motion frequency, or increase the sample rate.

Range, [clipping](M8_TWIN_CLIPPING.md) and validity are computed on the shifted field. Existing missing intervals remain at the same sample indices. A long interval alone leaves the sensor validity flag unchanged. Peak change compares normalized XYZ vectors by attempt index on the most complete selected path, using only pairs valid on both clocks. No valid pairs means no estimate.

## Exports and limits

The new CSV columns begin with `jitter_`. The original columns keep the nominal samples.

| Column | Meaning |
| --- | --- |
| `jitter_time_s`, `jitter_offset_us` | Shifted timestamp in seconds and signed offset in µs |
| `jitter_to_next_us`, `jitter_over_15ms` | Interval to the following attempt and a flag for strictly over 15,000 µs. Both are blank on the final free row. |
| `jitter_x_mm`, `jitter_distance_mm` | Signed axial position and magnet-to-sensor distance at the shifted time |
| `jitter_lateral_x_mm`, `jitter_lateral_y_mm`, `jitter_orientation_angle_deg`, `jitter_hand_shift_mm` | Optional motion values where applicable |
| `jitter_Bx_normalized` and matching Y, Z fields | Shifted sensor response. Check `jitter_sensor_valid`. Optional nominal µT, drift, drift range, clipping and signed limit columns follow the same conventions as the original path. |

The 15 ms threshold comes from [release review](M8_RELEASE.md). It is a timing diagnostic here. A slower configured sample rate can exceed this threshold even with very small offsets. The simulation does not infer whether a conversion was missed.

JSON version `M8.6B-jitter-1` includes the seed, bound and `magnetic.jitter` summaries. Restore the scenario and rerun to regenerate the CSV. With jitter disabled, earlier formats remain unchanged. The plots, bank loss and stroke planner use nominal times only. Timing perturbations do not alter archived replay, calibration data or mechanics. Interpolated positions cannot resolve dynamics absent from the source grid. [Offline validation](../../VALIDATION.md) establishes software behavior only.
