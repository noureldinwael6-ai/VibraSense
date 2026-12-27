# Synthetic missing conversions

Open **Start VibraSense Dev.bat → Simulation studio → Open scientific digital twin**. Expand **Magnetic field and sensor limits** and find **Synthetic missing conversions**. With the sample rate at 100 Hz, try a conversion rate of 50 Hz, zero loss and a two-second run. The initial conversion is ready at release. The 201 attempts include 101 fresh readings and 100 stale attempts. Download the CSV to inspect the separate `conversion_` columns.

Set **Conversion rate** to zero to disable this model. Earlier scenarios open with the model disabled.

## Two clocks and four outcomes

The [sensor conventions](M8_SENSOR.md) distinguish a read attempt from a new conversion. Here the synthetic sensor schedules conversions at `magnetic.conversion_hz`, a whole number from 1 to 200 Hz. Read attempts follow the nominal clock or the [jittered clock](M8_TWIN_JITTER.md) if enabled. `magnetic.conversion_loss_pct` is an independent failure probability for each scheduled conversion, from 0 to 100 percent. Its default is zero.

The first conversion is due at the first timestamp. Subsequent attempts consider completions strictly after the preceding attempt through the current read, including a completion exactly on that read. Each row has exactly one outcome.

| CSV flag | Meaning |
| --- | --- |
| `conversion_gap` | The existing contiguous gap hides the result, taking precedence over all other outcomes. |
| `conversion_stale` | No new conversion was scheduled in this interval. The previous XYZ is never carried forward. |
| `conversion_unavailable` | At least one conversion was scheduled and all failed. |
| `conversion_fresh_xyz` | The latest successful conversion in the interval supplies the reading. Identical consecutive values can both be fresh. |

`conversion_due` counts scheduled conversions in the interval. Multiple completions can occur between attempts. This count is a property of the synthetic clock. The hardware DOR flag cannot establish an exact loss count. Long read intervals, missing fresh values, saturation and communication errors are separate conditions.

## Signal and validity

Each attempt keeps its original row and timestamp. `conversion_time_s` is the completion time of the fresh value and `conversion_age_us` is the time from completion to read in microseconds. Position `conversion_x_mm` comes from linear interpolation of the cached axial trajectory or the analytic [hand hold](M8_TWIN_HAND.md). Lateral displacement, magnet rotation and drift are evaluated at completion. The hold uses a separate schedule from −2 s. The free schedule starts at zero without carrying an earlier value across release.

- Check `conversion_sensor_valid` before using normalized XYZ. Freshness alone cannot pass the reference or sensor range checks. The comparison against the original observation uses only valid pairs on the same attempt index, including motion and jitter when enabled.
- Unavailable, stale and gap rows have blank conversion times, ages, positions, normalized XYZ, dimensional XYZ, drift checks, clipped outputs and limit states. They contribute no values to paired differences or clipping counts. A fresh saturated value retains its modeled field and clipping diagnostics, with usability set to zero.
- Missing attempts remain in the sequence. There is no gap filling. The original columns, plots and pre-existing summaries remain reference outputs. The bank assumes regular observations, so bank fitting and stroke rankings are withheld while this model is active. The fixed-pose field check alone cannot qualify a sampled trajectory.

## Reproducibility and limits

The loss generator uses independent PCG64 streams keyed by `[seed, 4]` for free motion and `[seed, 5]` for the hold. A truncated geometric draw counts consecutive failures backward from the most recent scheduled slot until a success or the previous attempt. This avoids generating a large array of unobserved conversions. Base and comparison share the same schedule. At a fixed seed, enabling the conversion model preserves the original trajectory, sensor noise, gap indices and jitter sequence.

JSON version `M8.6B-conversions-1` includes the settings, reference version, attempt clock and `magnetic.conversions` summaries. The longest fresh interval is measured between successful completion times. It and the peak normalized difference are unavailable when the necessary observations are absent. Restore and rerun to reproduce the CSV. In Python, `observe_trajectory` exposes the extra arrays under `conversion`. With `faults=False` it omits this synthetic sensor effect.

Conversion phase, fault probability and readout are prescribed assumptions. Low conversion rates can miss motion between samples. No device identification, firmware behavior, physical accuracy or real missing-data rate follows from the [software checks](../../VALIDATION.md).
