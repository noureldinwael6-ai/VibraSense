# M8.2B · Release timing and review

## Recording

Open **Start VibraSense Dev.bat → Sensors & distance**. Follow the [connection and recovery precautions](M8_SENSOR.md). This workflow requires a board that advertises RAW1. The ordinary Windows launcher still opens M7.1.

1. Open **Recording limits**. The initial settings are 300 seconds total, 2 seconds before release and 20 seconds after. Choose a total of 1–1,800 seconds. Before can be zero. After must be at least 0.1 seconds. Both must fit in the total. Applied settings last for this page session. Each recording keeps its own plan.
2. Choose **Start raw recording**. Allow enough time to collect the requested history. [Mark equilibrium and the signed hold](M8_REFERENCES.md) when practical. The recording can proceed without either. The PC retains the entire sequence, including the preparation stage and rows outside the requested window.
3. Release and use **Mark release** when practical. The PC saves the operator's UTC action time and last committed tick. Data can still be in transit. That tick gives a lower bound on the action time. It cannot identify when mechanical motion began.
4. Choose **Stop and save** when ready. The total limit applies even without a mark. For a timed finish, enable **Stop after the first manual release mark** before starting. The first mark schedules a stop after the chosen post-release time. Further marks remain visible and cannot extend the deadline. The earlier of the total and post-mark deadlines wins. A late or early mark can affect coverage. Leave the option off if timing is uncertain.
5. Keep the board powered through the final transfer. On interruption resume on the same boot and profile. The timer uses the PC monotonic clock while connected and saved UTC timing to restore elapsed time on reattachment. Clock adjustments can affect that estimate. An expired limit requests stop on reattachment. An older recording without a plan receives the default limit starting at reattachment. During a link outage the PC cannot enforce a stop remotely.

## Review or correct an event

Studio automatically checks the sealed trace on the Sensors page. **Review release** also works offline via **Saved and interrupted recordings** for a completed transfer. A partial prefix must be recovered before review. Analysis runs on the PC outside the serial worker. A late, ambiguous or absent result cannot stop acquisition.

- **Suggested** shows a candidate row and an observation bracket. It describes the first sustained magnetic departure that the algorithm could distinguish. Motion may start before the bracket. Magnetic observations alone cannot establish the physical release instant.
- **Ambiguous** means there are competing changes, a poor hold match or uncertain follow-up. **No clear release** means the screen did not find adequate evidence. Neither result discards data.
- Inspect a candidate or a manual boundary, type a zero-based CSV index, then choose **Preview row**. The dashed line identifies the row. The preview shows up to 301 observations with separate XYZ scales. Missing axes and time breaks interrupt the lines. A manually chosen invalid tick remains labeled as missing fresh XYZ.
- Choose **Save release row** or **No reliable release**. The latest review takes precedence. Select a different row to correct it again. Automatic results and original manual marks remain separate. Revisions are local in `release_choices.sqlite3` beside the recording and bound to the metadata SHA-256. Back up the recording folder. The original evidence ZIP excludes subsequent revisions.
- The reported before/after window uses measured timestamps around the selected row. It stops at a timing break or recording boundary, reports insufficient coverage and counts invalid rows. No padding or replacement observations are added. Recordings saved before this feature lack the requested window.

## Engineering limits and interpretation

The host requests stop at 180,000 produced rows, a 64 MiB journal or low free space. The space check allows 16 MiB plus 1 KiB per expected row and 3,200 pending rows. It uses nominal 100 Hz for preflight and produced rows during acquisition. Storage is checked about once a second. These are stop thresholds. Driver delays, pending transfers and the final export can add time, rows or bytes. A disk or cable failure can still interrupt saving. Studio drains retained rows after STOP and preserves the board reason separately from the host stop reason. A storage or row-limit stop remains incomplete even if every retained row arrived.

`M8.2B-1` screens consecutive fresh XYZ runs, splitting at invalid readings, non-forward clocks and gaps over 15 ms. It compares 24-row neighborhoods on either side of a possible change every two rows. Axis-wise noise comes from scaled MAD and successive differences with a 0.5-count floor. The screen compares a robust vector shift to local spread and previous trend, checks sustained departure and direction, and measures XYZ rate over the actual elapsed time. The bracket extends from the preceding baseline vicinity through four rows after the first sustained departure. It is a heuristic timing range without calibrated confidence coverage.

The ranking favors departure from the most recent usable hold, a reversal or relaxation-like trajectory within up to 200 following rows, and movement toward the reviewed equilibrium. Up to five candidates are shown. Tied leading candidates remain ambiguous. A constant, brief or weak signal can yield no suggestion. Re-evaluation uses the current reviewed references. A trajectory label cannot establish the damping regime, displacement, viscosity or a qualified trial.
