# Synthetic release uncertainty

Open **Start VibraSense Dev.bat → Simulation studio → Open scientific digital twin**. Expand **Magnetic field and sensor limits** and find **Synthetic release uncertainty**.

1. Try a two-second run at 100 Hz with no other disturbances. Enter **20** for the early bound and **30** for the late bound, both in milliseconds.
2. Run the twin. The first three usable signals at 0, 10 and 20 ms have ambiguous timing. The signal at 30 ms and the remaining 197 signals are at or after every possible release in the window.
3. Add a [hand movement](M8_TWIN_HAND.md) to inspect the two seconds before simulated release. With the same settings, 198 usable hold signals precede the entire window. The last two, at −20 and −10 ms, are ambiguous.
4. Download CSV to inspect individual rows or save JSON to repeat the scenario. Set both bounds to zero to switch off. Older scenarios open with both bounds at zero.

## One assumed time origin

The simulated release is known. Free motion begins at 0 s, and the optional hold occupies negative time. The bounds ask how alignment would change if the release used to interpret the observations were early or late. A **single** assumed origin applies to the hold, base and comparison. No random number is drawn, no force is added and no sample moves. The bounds specify neither a distribution nor a measured confidence level.

Set `config.magnetic.release_early_ms` and `release_late_ms` independently from 0 to 2,000 ms, in increments of 0.001 ms. An omitted bound defaults to zero. The cap matches the modeled hold duration. If the early bound is positive and the hold is off, the twin reports missing early coverage and creates no extra rows. Coverage describes the attempted time span. A gap can still hide usable samples.

Let `E` and `L` be the early and late bounds converted to seconds. The alternative origin lies in `[−E, +L]` relative to the simulated release. At nominal elapsed time `t`, the range of elapsed times relative to that origin is `[t − L, t + E]`. For `observe_trajectory` the first supplied timestamp defines the simulated release. The original timestamps are preserved. Use relative seconds for absolute time coordinates of magnitude 2³² s or larger to retain microsecond precision.

| CSV phase | Condition | Interpretation |
| --- | --- | --- |
| −1 | Upper endpoint below zero | Before every assumed release |
| 0 | Lower endpoint below zero and upper endpoint at least zero | Ambiguous |
| 1 | Lower endpoint at least zero | At or after every assumed release |

A sample at the assumed release counts as post-release. The earliest endpoint is therefore ambiguous for a nonzero window and the latest endpoint is definitely post-release.

## Reading the exports

- `release_read_min_s`, `release_read_max_s` and `release_read_phase` describe every attempt. They use [jittered times](M8_TWIN_JITTER.md) when available.
- `release_signal_min_s`, `release_signal_max_s` and `release_signal_phase` describe usable observations. With [conversion timing](M8_TWIN_CONVERSIONS.md) enabled, they use conversion completion. Otherwise they use the attempt time. For example, a read at 17 ms can contain a conversion from 10 ms. With a 15 ms late bound, that read is definitely post-release while the signal remains ambiguous.
- Unusable observations retain the read bounds and have blank signal fields. `release_post_valid` is 1 only for a usable signal definitely at or after release. It leaves all existing freshness and sensor masks intact.
- JSON version `M8.6B-release-1` includes `magnetic.release` with the original model version, clocks, assumed bounds and summaries for each available trace. `post_min` counts definitely post-release usable signals. `post_max` also includes ambiguous usable signals. `first_possible_post_s` and `first_certain_post_s` are signal times in seconds relative to simulated zero, or null when absent.

Plots, field checks and any available bank rankings still use nominal release. No alignment is fitted or propagated into viscosity. Existing bank exclusions remain in force. The model leaves recordings, [operator marks and release analysis](M8_RELEASE.md), hardware timing and calibration unchanged. The bounds describe a synthetic sensitivity test only. They provide no physical accuracy or timing qualification.
