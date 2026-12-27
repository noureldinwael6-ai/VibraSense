# Check magnetic frequency against history

Run **Start VibraSense Dev.bat** and choose **Advanced → History**. Open a saved experiment, select **Compare with history**, choose the releases and select **Compare recordings**. Under **Magnetic frequency plausibility**, select **Check frequency against history**. Review the source IDs, observed frequencies and timing ranges in Hz. **Download frequency check JSON** saves the evidence and the decision.

This check asks whether the sampling and observed cycle timing on two releases allow a common magnetic frequency. It uses the two recordings directly. It works without fitting a model and ignores any [historical fit start](M8_HISTORICAL_INITIALIZATION.md) and fitted result.

## Reading the result

| History result | Interpretation |
|---|---|
| Timing ranges overlap | At least one frequency lies within both timing ranges of both releases. The shared range is their intersection. |
| Timing ranges are separate | The releases have disjoint peak ranges and disjoint crossing ranges. Check the recordings, setup and conditions before drawing conclusions. |
| Timing is inconclusive | The two timing methods give partial agreement without a shared range across all four intervals. |
| Plausibility check withheld | The pair fails the [comparison restrictions](M8_HISTORICAL_COMPARISON.md), lacks supported frequency observations or has insufficient unambiguous local timing. Inspect the listed reasons. |

The displayed ranges describe sensitivity to timing and cycle variation. They have no assigned confidence level. Peaks and crossings come from the same signal and share timing errors. A single historical release cannot define the normal variation of a fluid or prove a physical change. Agreement with a fit started from that history provides no independent validation. This diagnostic cannot qualify a trial, validate viscosity or update calibration.

## Evidence and calculation

1. The application reopens only the selected pair and checks the reviewed comparison ID. Mismatched batches, geometry, sensor settings or other conditions, missing evidence, synthetic sources and reconstructed recordings cannot support this check. A changed comparison or damaged original requires a fresh review.
2. Both releases must support observed magnetic frequency in Hz. The [existing timing checks](../app/turn_timing.py) require resolved references, at least six alternating turns, adequate sampling and consistent peak and crossing timing. The historical check requires one recovery section and one continuous supported run after release on the weighted coordinate. Excluded stretches such as an ambiguous tail are listed separately. The recovered frequency must lie within both local ranges.
3. Full cycles use successive peaks of the same sign or equilibrium crossings in the same direction. Each peak time can shift by the largest sample step in its run in either direction. Each crossing uses its original time bracket, including near-zero samples. For each method the longest allowed cycle gives the low frequency bound and the shortest gives the high bound by taking reciprocals in seconds. Bounds are inclusive. The comparison uses full precision before rounding for display.
4. The [frequency check](../app/historical_plausibility.py) intersects the releases' peak ranges and their crossing ranges separately. It then intersects the two shared ranges. No observations are pooled across runs or releases.

## Recheck and export

The local GET route `/api/experiments/{id}/history-plausibility?trial={selected}&historical={recording}&comparison_id={reviewed_id}` returns the original comparison with both source hashes, timing support, ranges, reasons, algorithm versions and a `check_id`. Row numbers start at zero and JSON stop indices are exclusive. The on-screen row numbers include the last displayed row. Adding `&download={check_id}` recomputes the check and verifies its ID before returning an attachment. Changing the recording selection clears the displayed check.
