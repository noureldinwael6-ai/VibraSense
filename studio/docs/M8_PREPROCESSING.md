# Inspect signal quality · M8.4A

See [What can be recovered?](M8_RECOVERY.md) for the M8.4B decisions, row ranges and interrupted recording workflow.

Open **Start VibraSense Dev.bat**. For a saved RAW1 recording, choose **Review release** or the guided **Analyze and review** screen. For buffered trials, open **Replay** in **Experiments & exports**. Select **Inspect signal quality**.

The plot shows signed magnetic motion in original row order. Each bar spans the minimum and maximum available values in that group. Orange identifies missing data or a timing break. Purple dots identify reconstruction. Use the CSV for individual timestamps and rows. The review is computed locally on demand. It cannot start, stop or qualify a recording. It leaves saved references, release decisions, acceptance and previous analyses unchanged.

## Replay an archived waveform · M8.5A

In **Experiments & exports**, choose one of the three water recordings or **Synthetic · MathLab case 11001**. Select **Replay recording**, then **Inspect signal quality**. To see the fit decision, switch to Advanced mode and expand **Compare methods and assumptions**. Choose **Refine with damped sinusoid**. A rejected fit leaves supported observed timing available. **Explore synthetic case 11001** still opens the separate model comparison directly.

| Source | Time and signal | Interpretation |
| --- | --- | --- |
| Water, both batches and the fault recording | 1,501 rows each. The original `t_ms` column spans 0–14,999 ms. XYZ values are counts. | Freshness is unknown. No independent static holds, selected release or paired probe temperatures. Four strong-field rows in the fault recording warrant review. A strong field alone cannot prove digital clipping. |
| MathLab case 11001 | 801 rows. The original `time_s` column spans 0–8 s. XYZ values are simulated counts. | The simulated release is aligned to row zero. Simulated reference holds cannot establish physical displacement, damping or viscosity. |

The plot shows seconds. The processed CSV uses microseconds. Studio checks the original archive bytes against the M7 SHA-256 fingerprints before analysis. A missing or changed source blocks that built-in replay. Preserve the file and check the original installation. The checks apply only to these four built-in examples.

## Read the export

Choose **Download original, processed CSV and manifest**. If an interpretation has changed, refresh the review first.

- `raw.csv` is a byte-for-byte copy of the source. Use its status, validity, axis bytes and flags where available. A recorded zero is distinct from a missing axis.
- Built-in replays include `source.archive` in the manifest with the original filename, columns, units, origin and hashes. The synthetic ZIP also includes its original `metadata.json` with the simulated setup inputs and reference holds.
- `processed.csv` preserves row order, including failed attempts. `row` is the zero-based file row after the header. `tick_us` is the instrument timestamp in microseconds, unwrapped for RAW1. A segment changes on a timing or sequence break. No extra observations are inserted. Empty cells mean unavailable.
- `manifest.json` records the version, parameters, source identity, release selection, reference evidence, uncertainty inputs, stage counts, continuous intervals, and SHA-256 hashes of both CSVs. Starts are inclusive and stops exclusive. RAW1 uses the existing sealed evidence and reference and release histories. New buffered trials record input hashes at save time. Older buffered trials without stored hashes have only a read-time fingerprint. Archived water exports have unknown freshness. Synthetic and practice data remain diagnostic.

| Column | Meaning |
|---|---|
| `observed` | Recorded XYZ passes the available freshness and clipping checks. Historical exports explicitly flag unknown freshness. |
| `retained` | Observation kept after rejecting faults, flagged nonlinear plateaus and isolated impulses. |
| `reconstructed` | Explicitly bridged vector. An impulse may be both observed in the original and replaced in the processed copy. |
| `reliable` | At least five consecutive retained rows within one timing segment and stage. This describes local data continuity only. It says nothing about parameter identifiability. |
| `flags` and `spike_axes` | Source warnings, timing or sensor faults and axes involved in an isolated impulse. |
| `clean_x/y/z` | Counts from a retained or explicitly reconstructed vector. |
| `signal` | Selected signed magnetic coordinate before smoothing and trend removal. |
| `weighted` and `pca` | Signed fraction of a measured hold and robust principal component in noise units, respectively. |
| `transverse_sigma` and `quadratic` | Distance from the reference line in noise units and a bounded dimensionless nonlinear candidate. Both require retained observations. |
| `filtered` and `detrended` | Separate comparison series. The `filter_applied` and `trend_applied` masks identify their support. |
| `displacement_mm` | Optional rechecked [signed ruler](M8_RULER.md) series for a qualifying physical buffered trial. Never derived from reconstructed vectors. |

## Processing decisions

**Continuity.** The nominal sampling period is 10 ms. Nonpositive intervals, intervals outside 5–15 ms and sequence breaks split runs. Stale and I/O failures are missing. Overflow and digital rails remain gaps. The 18,000-count warning is an advisory for the historical model. A skipped conversion alone can coexist with fresh data. Review hardware status separately.

**Repair.** An impulse must deviate from the timestamp-weighted neighbour prediction by more than both 75 counts and ten estimated noise scales, with a strong immediate reversal. At most two missing or impulse rows are eligible, spanning at most 35 ms between retained endpoints. Two good observations on either side must support a smooth continuation within ten noise scales plus 35% of the span change per axis. The interpolation uses actual ticks and never crosses a stage boundary, timing break, rail, overflow or suspected plateau. Unexplained missing vectors stay blank. The original observations and row masks remain available even for rejected runs.

**Noise and direction.** The pipeline estimates covariance from stationary reference windows or time-weighted neighbour residuals. It limits outlier influence, shrinks off-diagonal terms and uses at least a one-count noise floor. With a reference separation of at least eight noise scales, inverse covariance weights define the signed projection. Otherwise robust PCA uses whitened vectors, bounded leverage and five orthogonal-residual reweighting iterations. It needs a dominant fraction of at least 0.65 and RMS of at least three noise scales. The fallback is a median-centred signed axis with high spread relative to noise. Without anchors the sign is a convention.

**Trajectory.** The transverse residual can reveal lateral or nonlinear motion. Equal, marked opposing holds enable a quadratic XYZ path through the two holds and equilibrium. Its signed inverse requires monotonicity with slope margin, sufficient separation, a position within the two holds and an XYZ residual within six noise scales. This is a magnetic comparison. A physical distance requires the full original approved ruler and all current checks.

**Stages and sensitivity.** Reference windows and the selected release define stage boundaries. Buffered data can identify a hold matching the measured reference before the onset cue. An unresolved or explicitly rejected release stays unresolved. A final quiet half-second near equilibrium is labelled a rest candidate. A median endpoint trend is shown only between separated stable rest windows with continuous support. A single static window yields a local drift estimate only. Slow motion can resemble drift. The five-tick local quadratic comparison uses actual timestamps, no padding and no reconstructed rows. Neither comparison changes the displayed unfiltered trace or existing damping results.

These thresholds are engineering choices for review. [Software tests](../../VALIDATION.md) exercise jitter, clipping, drift and simulated oscillations. Physical performance and accuracy remain unverified.
