# Review sustained frequency shifts

Run **Start VibraSense Dev.bat** and open **Advanced → History**. Open a saved experiment and choose **Compare with history**. Select one release and a historical recording, then **Compare recordings**. Under **Frequency anomalies**, choose **Check for sustained shifts**.

| Result | How to read it |
|---|---|
| Sustained frequency shift | Review the marked rows of the selected release. The result gives the direction, number of cycles, recording times and minimum gap to the historical range in Hz. Check the original signal, mounting and release conditions before interpreting a shift. |
| No sustained shift flagged | No supported sequence met the rule. Shorter changes or departures outside the supported run may still exist. |
| Departure check withheld | The pair or timing support is insufficient. Read the reasons before choosing another recording. A withheld decision has a null flag. |

Expand **Selected cycles and timing ranges** to inspect each peak and zero-crossing estimate. The selected recording is the one being checked. Reversing the pair changes the historical range and can change the result. The display uses zero-based row numbers with the last row included. JSON stop indices are exclusive.

## Decision rule

1. The application rechecks the [reviewed pair](M8_HISTORICAL_COMPARISON.md), including its checksums and recorded conditions. It uses the original clock and the [magnetic frequency plausibility check](M8_HISTORICAL_PLAUSIBILITY.md). Incompatible batches, changed sensor settings, missing support, inconclusive timing and unresolved releases cannot authorize a flag.
2. Within one supported post-release run per recording, a peak period spans a turn and the next turn of the same sign. Its paired crossing period spans the corresponding equilibrium crossings of the same direction. The check starts at the first supported turn and advances by two turns at a time. Each method counts full cycles once. Adjacent cycles share endpoints, and both methods use the same signal.
3. Peak times allow one maximum local sample step on either side. Crossing times use their recorded support brackets. The longest and shortest allowed periods give the lower and upper frequency bounds by taking reciprocals. The two ranges must intersect for a cycle to count. Each release needs at least three consecutive supported cycles.
4. The historical range extends from the lowest to the highest bound across **all** supported historical peak and crossing intervals, including both phases. In the selected release, both ranges must lie wholly above that range or wholly below it for **at least three consecutive cycles in the same direction**. Touching or overlapping the reference, a disagreement between methods or a direction change breaks a sequence. The reported gap is the smallest distance between the flagged cycle ranges and the reference.
5. The whole-release ranges can overlap even when one part of a recording shifts. The cycle table locates that part. Decisions use unrounded values.

Three cycles is a conservative operator-review rule chosen to exclude isolated departures. It has no measured false-alarm probability. The ranges describe sampling sensitivity. One historical release cannot define a normal population, establish accuracy, identify a failure or prove a physical change. The check uses no fitted frequency or historical model seed. It changes no acquisition settings, quality thresholds, trial acceptance or calibration.

## Evidence

**Download departure check JSON** saves source identities, original hashes, the reviewed comparison, timing evidence and exclusions, cycle ranges, thresholds, event rows and clock times. The local GET route `/api/experiments/{id}/history-anomalies?trial={selected}&historical={recording}&comparison_id={reviewed_id}` reads only those two recordings. Adding `&download={anomaly_id}` recomputes and verifies the result. If the sources change, compare the recordings again.
