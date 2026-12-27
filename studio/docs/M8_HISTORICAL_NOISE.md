# Compare pre-release hold noise

Run **Start VibraSense Dev.bat** and choose **Advanced → History**. Open an experiment with buffered trials, choose **Compare with history**, select two releases and choose **Compare recordings**. Under **Pre-release noise**, choose **Compare hold noise**. Expand each source's statistics for details or choose **Download noise JSON** to keep the full result.

## Reading the table

The table shows the sample standard deviation (SD) of each magnetometer axis in original digital counts. It uses only recorded samples during a screened hold before release. A difference is selected SD minus historical SD, calculated before rounding. A positive difference means more scatter in that selected window. It does not establish a change in sensor performance.

| Display | Interpretation |
|---|---|
| Number | The observed counts varied on that axis. A numeric difference also requires a compatible pair. |
| Flat | No change at integer resolution. The observed SD in JSON is zero and the noise below one count is unresolved. The difference is withheld. |
| Withheld | The hold or comparison lacks support. Read the reasons and check the source windows. |

Each source has its own trial ID, rows, elapsed time and median sample spacing. Row indices start at zero. The displayed range includes the last row. The JSON stop index is exclusive. Recording totals of reconstructed and unavailable samples describe the whole release. Those samples never contribute to a hold statistic. A skipped conversion flag records an intervening sensor conversion that was missed. Only fresh, usable stored samples contribute.

The additional statistics are the axis median, unscaled median absolute deviation from that median, root mean square of successive count changes and maximum minus minimum. All use counts. The calculation uses no filtered values, baseline correction, field conversion, floor from a processing model or inferred noise from motion.

## How the hold is chosen

- The [buffered preprocessing check](../app/preprocessing_review.py) searches backward from five samples before the recorded release, stopping at a reference mismatch, fault, timing break or 60 rows. Each axis must stay within four times its recorded held scatter, using a minimum scale of one count. A continuous hold requires at least 20 rows. Neither the equilibrium summary nor a possible rest at the end supplies these samples.
- The [noise review](../app/historical_noise.py) checks physical origin, source hashes, configuration and the observed, retained and reliable row masks. It rejects reconstructed values, discontinuities and field warnings within the hold. It uses the original XYZ values preserved by [preprocessing](M8_PREPROCESSING.md).
- A local stability screen divides the hold chronologically into four nearly equal blocks. Per axis, the screen scale is the larger of one count and the RMS step divided by √2. If the span of the four block medians or the offset of the overall median from the held reference exceeds three scales, or if the sample SD exceeds two scales, the entire hold is withheld for possible motion or drift. This heuristic cannot exclude all motion. Its one-count minimum is used only for screening.
- The [recording comparison restrictions](M8_HISTORICAL_COMPARISON.md) also apply. The holds must have equal sample counts and their median tick intervals must differ by at most 5% of the smaller interval. Only axes with variation in both holds receive a difference. A supported local window can still be shown when the other recording is unsuitable or the pair differs in batch, setup, temperature, stretch or sensor configuration.

Screening selects quiet samples and can bias scatter downward. Residual motion, changes in the magnetic field, quantization and sampling may also affect the values. One short hold cannot establish a sensor noise floor, device accuracy or a population distribution. The hold screen and spacing rule are diagnostic choices for this view only. No acquisition settings, quality thresholds, calibration records or trial decisions change.

## Evidence and export

The local GET route `/api/experiments/{id}/history-noise?trial={selected}&historical={recording}&comparison_id={reviewed_id}` rechecks the selected recordings and requires the reviewed comparison ID. The JSON includes that comparison, source identities and hashes, conditions, window and timing support, screening criteria, axis statistics, differences and limits. The field `preprocessing_noise_source` identifies the separate preprocessing estimate for context. It supplies none of the displayed SDs. Adding `&download={noise_id}` recomputes and verifies the result before download. If the evidence changes, review the pair again.
