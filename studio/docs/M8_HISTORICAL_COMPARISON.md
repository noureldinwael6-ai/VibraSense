# Compare a saved release with history

Run **Start VibraSense Dev.bat**. Choose **Advanced → History**, open a saved experiment with at least one buffered trial and choose **Compare with history**.

1. Select one release. The first accepted trial is selected initially if available. Review trials remain visible.
2. Choose an archived water recording, the synthetic MathLab example or another saved experiment. For saved experiments, select a historical release. You can compare two distinct releases from one experiment.
3. Select **Compare recordings**. Read the conditions and limits before interpreting the table. **Source details and limits** gives the original checksum, origin and recorded conditions. **Observation support** explains how each value was obtained or why it was withheld.
4. Choose **Download comparison JSON** to save this result. Changing a selection clears the previous result. If evidence changes before export, run the comparison again and inspect the new result.
5. Choose **Check frequency against history** to [compare the peak and zero-crossing timing ranges](M8_HISTORICAL_PLAUSIBILITY.md) on the two original recordings.
6. Use **Check for sustained shifts** to [locate magnetic frequency departures](M8_HISTORICAL_ANOMALY.md) lasting at least three cycles.
7. Choose **Compare hold noise** to [review the scatter of the original XYZ counts](M8_HISTORICAL_NOISE.md) in each supported pre-release window.
8. To try a [historical starting frequency](M8_HISTORICAL_INITIALIZATION.md) for a damped sinusoid, use **Fit selected release** under the comparison. This separate diagnostic starts with local timing by default.
9. Choose **Plan calibration checks** to [review coverage and remaining independent measurements](M8_HISTORICAL_PLANNING.md). The planner leaves calibration records and approvals unchanged.

## Interpreting the table

Each column is evaluated independently through [preprocessing](M8_PREPROCESSING.md) and [recovery](M8_RECOVERY.md). The table retains the supported observations even when a comparison is refused. Missing values remain null in JSON. A difference is **selected minus historical**, calculated before display rounding. No pooling, ranking, model selection, calibration or change to trial acceptance occurs.

| Observation | Interpretation |
|---|---|
| Magnetic period (s) and frequency (Hz) | Timing of supported oscillations. Short sections may support period alone. |
| Magnetic amplitude decay (1/s) | Loss of local signal amplitude. Mechanical damping and viscosity cannot be inferred from this observation alone. |
| Magnetic drop time (s) | Time from 80% to 40% of the held signal for a supported referenced fall. Oscillations can make this unavailable. |
| Full ruler excursion (mm) | Peak to peak on the complete rechecked signed trace. Both releases must use the same ruler revision. The sensitivity interval adds and subtracts twice the sum of the two position allowances from the difference, accounting for both extrema of each trace. This is a sensitivity check without a probability interpretation. |

## When differences are withheld

The [evidence screen](M8_HISTORICAL_EVIDENCE.md) checks recorded batch, geometry, temperature, stretch, sensor and firmware conditions. Missing entries cannot establish agreement. Only a saved campaign registration for the individual trial supplies its batch. Matching fields describe recorded conditions only. They cannot rule out unrecorded changes to a rig.

Differences require distinct original samples, checked input hashes, physical origin, accepted trials with passing automated quality, reliable continuous data, measured references and release support. The comparison also checks for strong field flags, temperature drift over 0.5 °C, matching method, apparatus, fluid, experiment kind, density, held direction and ruler revision. A displacement experiment requires a reliable rechecked ruler. Each row still needs support on both sides. A descriptive difference alone does not demonstrate a physical change.

Water batch 1, its fault recording and batch 2 retain individual identities. Their temperature, stretch, reference pair and freshness are unresolved. The qualitative position report cannot supply those quantities. The synthetic example, unverified legacy inputs and traces with reconstructed rows cannot justify a difference. Interpolated calibration data and report excerpts are outside this recording picker.

## Reproducing a result

The local GET route `/api/experiments/{id}/history-trials` returns picker metadata for one experiment. `/api/experiments/{id}/history-comparison?trial={selected}&historical={recording}` reads the two selected inputs. It skips experiment-wide inference and model fits. Missing inputs or a failed recording checksum prevent the report. If secondary context is invalid, the source can remain visible with its classification withheld.

The JSON includes versioned evidence, raw hashes, source IDs, conditions, release and section support, recovery decisions, limits and differences. The `comparison_id` binds the result through the repository's canonical JSON hash. Appending `&download={comparison_id}` recomputes the report and requires the same identifier before returning an attachment. The ID checks consistency and does not certify the underlying measurements.
