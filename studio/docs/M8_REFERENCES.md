# Adaptive equilibrium and stretch references · M8.2A

## During a raw recording

1. Open **Start VibraSense Dev.bat → Sensors & distance**. Use the [existing connection and buffer precautions](M8_SENSOR.md). Start raw recording before the reference holds. A RAW1-capable board is required.
2. Let the ball settle, then choose **Mark equilibrium**. Keep the sensor below the beaker. For each initial stretch, pause at the held position and choose **Mark + hold** or **Mark − hold** according to the experiment's sign convention. Studio never infers the sign from field strength.
3. Each press saves the last 100 committed rows, or fewer if necessary. At the nominal 100 Hz this is about one second. PC reception can lag motion. The last committed tick is a lower time bound. Even an empty interval is recorded. The receiver continues while estimates are calculated.
4. Use **Review references** to see each axis, its count range, the chosen window and earlier attempts. **Inspect this interval** loads a past choice. Change the first and last row, both included, then **Preview rows**. Aim for at least 20 consecutive fresh observations. You can select up to 500 rows. Choose **Save selection** to add a revision. Close review to return to **Stop and save**.
5. After saving, open **Saved and interrupted recordings → Review references** for a sealed recording. You can add intervals even if no marks were made during recording. An interrupted transfer must be recovered before editing saved evidence. Keep the recording directory and its local revision database together when backing up.

## Reading the result

- **Estimated** means a steady window was found with the available recording settings and no selection warnings. Strong counts remain visible. High sensitivity near the magnet can amplify small motion. A field advisory alone does not identify a fault.
- **Provisional** gives a usable description with limitations, for example motion, incomplete coverage, missing RAW1 settings, a possible flat top, or a hold too close to equilibrium. Inspect the trace or select a steadier span.
- **Unavailable** preserves the attempt when settings conflict or there are too few consecutive fresh XYZ readings. Missing observations are never filled. A failed hold leaves the equilibrium intact.
- XYZ, uncertainty, noise and trends are in axis order. The plotted axes have separate scales. The comparison equilibrium is the newest estimated equilibrium, otherwise the newest steady provisional one, otherwise the latest provisional one with values. Hold comparisons are recalculated on review, including after equilibrium correction. The original marks and choices remain available.
- Only enter the **measured offset magnitude** in mm if independently known. The hold sign supplies direction. The reported vector is the average field change per mm between two distinct steady windows with adequate separation. It describes that measured span only. It cannot establish a local derivative, calibrate distance or qualify viscosity.

## Estimator and provenance

`M8.2A-1` uses the existing fresh-vector and register rules. Invalid, stale, overflow, incomplete, rail and rejected observations interrupt the usable runs. A duplicate or reversed tick or an interval over 15 ms splits a run. A normal 32-bit timer wrap is unwrapped. Full runs and overlapping 50- and 20-row windows compete. Prefer a steady window ending at the boundary, then length, then recency.

The estimate is the coordinate-wise median. Local noise per axis is 1.4826 times the median absolute successive difference about zero divided by √2, with a one-bin quantization floor of 1/√12 count. Four time-ordered block medians give a linear trend and a between-block range. The largest of absolute fitted change, block range and scaled MAD divided by local noise across axes must be at most 3 for the steady label.

Covariance uses sample deviations capped at four times the larger of scaled MAD and local noise. No stored count is clipped. The descriptive uncertainty per axis is the maximum of quantization floor, covariance-derived standard error, block median standard error and half the absolute fitted change. This is a screening estimate without calibrated confidence coverage. Hold SNR divides vector separation by the combined projected noise and endpoint uncertainty in quadrature. Overlapping windows withhold comparison. SNR below 3 warrants review. These thresholds are software heuristics awaiting instrument validation.

Live marks carry boot ID, recording ID, UTC, unique choice ID, role and a half-open row interval in `events.jsonl`. Live review checks journal packet hashes and recomputes plateau flags from the preceding samples. Saved review verifies the metadata, CSV and event ledger. Post-save choices are appended separately to `reference_choices.sqlite3` with the metadata SHA-256 and choice checksum. The original Evidence ZIP remains unchanged and excludes later choices. Review recomputes estimates from the original observations. No estimate becomes a legacy hold command, accepted trial or physical measurement certificate.
