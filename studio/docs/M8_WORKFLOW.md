# Record, review and repeat · M8.2C

For commissioning, double-click **New commissioning attempt.bat** before each attempt. It saves a [guided worksheet](M8_COMMISSIONING.txt) under `%LOCALAPPDATA%\VibraSenseCodex-M8-Dev\commissioning` and opens it in Notepad. Save your observations with Ctrl+S. Keep the same sheet when resuming an interrupted transfer.

Use **Start VibraSense Dev.bat**. The packaged launcher still opens M7.1. This guide requires continuous RAW1 support. Demo and older buffered workflows remain separate. The magnetic sensor sits below the beaker.

## Record one attempt

1. Connect the confirmed instrument. If it has a pending recording, recover that first. Opening a serial port may reset the board.
2. Open **Test fluid** or **Calibrate with fluids**. Choose the apparatus and enter the sample, conditions and planned stroke. Keep actual ruler readings separate. Choose **Start guided recording** before settling the ball. This uses a five-minute cap, two seconds of pre-release history for review and the selected post-mark duration. To use custom limits for an existing sample, open **Sensors & distance → Recording limits**, then **Guide a recording**. Choose the sample and apparatus together and press **Start recording**.
3. Check that the saved count is advancing. Let the ball settle and mark equilibrium. Move to the initial stretch and mark the hold. Enter **Measured hold magnitude (mm)** only if measured. For enhanced references follow the negative hold, return to equilibrium and positive hold prompts. [Review the marked intervals](M8_REFERENCES.md) if needed. An imperfect interval does not cancel the recording.
4. Optionally choose **Show release cue**. Follow the PC. The prompt appears briefly only during live recording with a hold mark, recent saved rows, sufficient history and time remaining. It does not release anything. You can release manually. Press **Mark release** as you let go. The cue request, your mark and any estimated onset are distinct events.
5. Keep recording through damping and return to equilibrium. Choose a long enough duration in advance. The post-mark timer starts at **Mark release**. The total limit still applies without a mark. Stop and save when finished or let the timer finish. Keep the instrument connected through saving. If interrupted, recover the same recording before starting another.
6. Choose **Analyze and review**. Check the sample, mark order, losses and timing. If the onset is ambiguous, use [Review release](M8_RELEASE.md) to inspect and select a defensible row or leave it unresolved. Reopen **Analyze and review** after any correction. **Repeat recording** on the saved run starts a separate attempt with the same conditions and limits and fresh marks. Start a new sample for a changed setup.
7. Find earlier runs under **Saved and interrupted recordings** in **History** or **Sensors & distance**. Keep the evidence ZIP and the profile. Later review decisions are stored separately from the original archive.

**LCD.** The compatible display can show a keep-connected message before recording and review or retest after the transfer closes. RAW1 suppresses LCD updates during capture and draining. Follow PC state, counts and prompts throughout. The guide also works without a display.

## Interpret a saved run

The `M8.2C-1` snapshot preserves the sample and apparatus at start. A repeat links to the prior recording and its metadata digest. Saving a run never accepts a trial.

- Motion spans the observed post-release rows. XYZ peak-to-peak values are magnetic counts. The optional projection uses `d = hold − equilibrium` and `(B − equilibrium) · d / (d · d)` with ordered matching references and hold signal-to-noise ratio of at least three. Its dimensionless values describe direction and relative change. Min/max bins retain excursions and flag gaps. This is not a displacement calibration.
- The historical FINAL4 diagnostic uses at most 100 pre-release and 1,500 post-release rows within the selected window. It needs a complete run, matching settings, reviewed or resolved onset, ordered estimated references, at least 50 post-release rows, fresh XYZ, sensor status and increasing elapsed milliseconds. Values reaching 18,000 counts on any axis exclude this diagnostic only. Unavailable results carry a reason.
- FINAL4 requires a hold tied to the selected equilibrium. Stale readings, overflow, a possible field plateau or a gap above 15,000 µs prevent this comparison. A skipped conversion with fresh XYZ retains its original status byte. Elapsed time starts at the first selected input row. The adapter subtracts unwrapped microseconds before dropping submillisecond fractions.
- The review provides no viscosity, physical release-time guarantee or certification of sensor accuracy. Preserve weak, incomplete and out-of-range attempts for inspection.

### V6 magnetic preparation · M8.5A

In Advanced mode, open **Analyze and review** and expand **V6 magnetic preparation**. This comparison uses the original V6 waveform checks. It needs a completed recording with verified settings, stable matching equilibrium and hold windows, a measured hold distance, a selected release, at least 28 preceding observations and at least 10 seconds after release. Record the actual hold distance when marking the hold. A planned stroke cannot supply it.

The adapter retains up to 80 preceding ticks and up to 20 seconds after release within the requested post-release span. The buffered limit is 3,200 rows. XYZ must be fresh with 5–15 ms spacing. The static reference scatter is the per-axis sample standard deviation of the selected observations. If the original engine would round exactly 10 seconds below its minimum, the adapter can omit optional leading context while retaining the 50-tick hold check. It reports the adjusted range and leaves all post-release rows intact.

V6 reports its own local onset and repairs in original row numbers. D is a magnetic decay index and E5 integrates squared normalized magnetic signal over the first five seconds. The final offset uses the last second. The final spread is the 95th minus 5th percentile over the last two seconds. Both are shown relative to the measured hold. A stationary displaced tail or renewed motion can invalidate the preparation.

RAW1 records a probe snapshot without an independent before-and-after temperature pair. The adapter passes the buffered firmware's missing-reading code internally to V6 preparation. It never copies a snapshot or an external sample temperature into both fields. No inverse fit, viscosity or calibration is available through this comparison.

### V6 inverse and reference input checks · M8.5A

For a buffered experiment, select **Check V6 inputs** to inspect the latest release. This reads the saved trial and prepares its waveform locally. It checks the capture ID, row count and any saved raw and metadata hashes. The check runs no simulations and writes no reference. Starting the virtual comparison repeats the checks and sends the checked data to the worker.

| Recording | Supported use |
| --- | --- |
| Guided RAW1 | Magnetic diagnostics only. In **V6 magnetic preparation**, review the missing inputs. A single probe snapshot plus a sample temperature still lacks two probe readings. |
| Buffered physical liquid | Conditional comparison if all inverse checks pass. Unknown and blind liquids cannot supply a reference. |
| Buffered known liquid | The same comparison, with separate checks for possible reference use. Passing these checks leaves trial approval and calibration unchanged. |
| Dry control or practice | No live liquid inversion or reference use. Synthetic benchmarks run separately offline. |

For a standalone comparison, resolve any fatal trial or V6 preparation faults. Check that the peak field stays below 18,000 counts. Supply independently measured density of 700–1,500 kg/m³, actual stroke of 5–45 mm and at least 10 seconds of motion data after onset. Both probe readings must be valid and within 1 °C of each other. The stored temperature must equal their mean and fall within 0–100 °C. V6 limits its scoring grid to the observed time. The separate M2 V6 comparison requires at least 15 observed seconds.

For reference use, the physical release must also pass automated and operator review. Record the independent source of the known viscosity and its value from 0.3 to 10,000 cP. The transverse ratio must be at most 0.18 and the absolute final offset at most 7% of the hold. The comparison never uses the known viscosity to choose an answer. No profile is fitted or approved here.

The [archived synthetic replay](../../VALIDATION.md) illustrates why the range matters. The ranked candidate was 3.73 cP, yet values from 0.30 to 227.76 cP spanned the compatible set. This ambiguous model result establishes no physical measurement accuracy.
