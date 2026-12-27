# Compare one saved waveform with the base simulation

Open **Start VibraSense.bat → Simulation studio → Open scientific digital twin**.

1. Choose one saved buffered trial under **Magnetic replay**. For physical trials, select the same measured apparatus. Match the recorded positive hold in millimetres, density in kg/m³ and temperature in °C.
2. Set the duration to cover the whole recording from its release cue to the final tick. Use the fixed base pose and nominal clock. Turn off lateral motion, magnet rotation, timing jitter, conversion simulation and release uncertainty.
3. Select **Run simulation**. The response panel shows the XYZ difference and coverage or explains why a score was withheld. The original residual always scores the base simulation. The separate [candidate comparison](M8_TWIN_SEARCH.md) ranks compatible alternatives.
4. Use **Residual CSV** to inspect individual observations. **Config JSON** includes a compact `waveform` report. Restoring the scenario runs the checks again. The original recording must be available in the current profile.

## When a comparison is supported

The trial must be complete, pass its original quality checks and retain matching SHA-256 receipts for the raw CSV and metadata. A sequential index, increasing ticks, a saved onset cue, rest and positive hold vectors with a span of at least 250 counts, and a distinguishable simulated rest-to-hold response are required. The 18,000-count replay limit applies per axis to references and observations. This limit defines the replay model’s range.

Physical trials require acceptance, automated quality approval, measured placement, matching apparatus and firmware signatures and matching sensor configuration readback. Stroke tolerance is 0.001 mm. Density must agree within its stated uncertainty, or match when none is supplied. Temperature must agree within the setup uncertainty. The recording and simulation must share the sensor axis convention. The model assumes the entered pose, motion parameters and fluid properties. The comparison does not estimate them.

Demo practice trials are labeled separately and must have passed practice checks on the corresponding apparatus. The prototype demo uses illustrative geometry. Historical water CSVs have no verified freshness, static references or release cue and remain replay-only. This comparison uses the existing buffered replay selector. It does not import RAW1 recordings, edit [release reviews](M8_RELEASE.md), or update training or calibration.

## What the score means

The recorded zero is the existing onset cue. It may differ from physical release. The model starts at simulated zero. The calculation fits no time shift, gain or rotation. No operator mark, pre-release sample or simulated uncertainty window is used to move the origin.

Each side subtracts its own rest field and divides by the length of its own positive hold minus rest vector. At each recorded time, subtract the normalized simulated XYZ from the normalized recorded XYZ. The result is dimensionless. An X difference of 0.1 corresponds to one tenth of a reference span on that axis.

Only the simulation is linearly interpolated. Exact samples need only their own valid mask. Interpolation requires both adjacent simulated samples to be valid. The method never extrapolates or fills recorded gaps. Configured offsets, drift, noise and spikes in the base output remain visible. The replay mask excludes stale, invalid, overflow and out-of-range readings.

Each usable interval gives half its elapsed time to each endpoint. Intervals require two adjacent paired readings, no intervening invalid simulation sample and a recorded time step of at most 15 ms. A paired point with no usable neighbor has zero weight. Coverage is the sum of usable durations divided by the entire cue-to-end duration. The software requires at least 50 contributing points and 80% coverage. These are screening choices without physical qualification.

For each axis, take the square root of the time-weighted mean squared difference. The vector score is the Euclidean length of those three RMS values. A small score describes agreement over the covered time only. It cannot establish physical accuracy, identify viscosity or validate a calibration. [Bank compatibility](M8_TWIN_BANK.md) remains a separate synthetic calculation.

## Audit the result

The CSV retains each post-cue row including the cue, the trial source, capture digest, original row index and microsecond timestamp, elapsed seconds, paired status and masks. Missing values are blank. `to_next_used` marks intervals included in the RMS. Match `capture_sha256` to the JSON report, which also identifies the two raw input hashes, source, model scope, timing, coverage and exclusion counts. The original trial and trajectory CSV are unchanged.
