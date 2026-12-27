# Recovering diagnostics from imperfect recordings · M8.4B

See [Choosing an analysis method](M8_SELECTION.md) for quick selection and optional refinement in Advanced mode. The recovery decisions below stay available alongside the comparison.

Use **Start VibraSense Dev.bat**. In **Review release**, **Analyze and review** or a trial or water **Replay**, choose **Inspect signal quality**. For an interrupted recording, open **Saved and interrupted recordings** and choose **Inspect latest interrupted prefix** after a prefix has been exported. This reads only committed evidence. It sends no board commands. A prefix cannot establish how much motion followed the last stored sample.

## What can be recovered?

Each result has its own status, units, reason and supporting rows or sample context. The view cannot accept a release, change a reference, correct a marker, approve a calibration or supply a training input. A normal recording end can still leave damping unfinished.

- **Recording** checks the stored end condition, available vectors and clock continuity. An archival export without an end condition can remain unknown. A skipped sensor conversion alone does not establish a missing host observation.
- **Period and frequency** use signed motion. With four or five consistent turning points a local period may be visible while frequency is withheld. Six or more turns support a frequency estimate. When the longer stretches disagree, use the local results in **Rows used and excluded**. A late cue or an explicitly rejected release stays as recorded. Motion before the cue or without an onset remains a local observation with no inferred release time.
- **Magnetic envelope loss** estimates the local decline of the signed magnetic oscillation. For a nonoscillating, referenced fall the view can instead show elapsed time from 80% to 40% of the hold. Both are magnetic features. Neither supplies a physical damping coefficient or a viscosity calibration.
- **Displacement** is the peak-to-peak excursion on a rechecked [signed ruler](M8_RULER.md) for an accepted physical buffered trial. Motion must exceed twice the ruler uncertainty screen. **Speed** additionally requires the saved filtered 99th-percentile estimate and fresh timing within 10% of the median. **Mechanical damping** is a conditional amplitude decay rate β in inverse seconds. It requires resolved alternating ruler positions about equilibrium after the recorded onset, a stable period and a falling envelope, assuming a linear damped oscillator. A magnetic fit cannot satisfy this requirement.
- **Viscosities** remain withheld for the recovered waveform. An eligible complete buffered trial may display a separately identified empirical sample estimate from the existing experiment report. That report requires accepted comparable releases and a current, in-scope model revision. Kinematic viscosity additionally requires a consistent measured density and conversion. A single recovered period cannot qualify either viscosity.

## How the rows are chosen

The [preprocessing masks](M8_PREPROCESSING.md) are retained. Timing discontinuities, static references, quiet rest candidates, hard sensor faults and unbridged gaps split the search. The software can compare observed turns on either side of an already screened one- or two-row bridge. It discards the reconstructed values before detecting turns or estimating amplitude. A stretch needs at least 90% retained rows. No estimate joins time across a reset.

Turning points must alternate and have prominence and swing height at least eight projected noise scales. The algorithm checks the intervening observed signal against a smooth half cosine at the actual timestamps. The allowed RMS difference is 12% of the swing. This rejects many stepped or noisy records with coincidental peak spacing. It can also reject strongly distorted real waveforms. Each half-cycle needs at least four retained sample intervals. Its time must be 27–73% of the initial period estimate. Same-direction spacings must stay within 12% of that initial estimate.

The median same-direction spacing in each stretch gives its period. Frequency uses the reciprocal of the median period of stretches with at least six turns. If these are absent, shorter stretches may still yield a period. Periods spanning more than 10% of their median are reported separately. The screen estimates observed repetition, without proving a mechanical fundamental or excluding aliasing.

Envelope fits use half the difference between adjacent extrema at the midpoint of their times. A straight line fitted to log amplitude yields a local loss rate. The fit stops before a swing falls below 20 noise scales, since selecting peaks near the noise floor can overstate late amplitudes. Stretches with fewer than five swings above that threshold can contribute timing only. The slope requires five consecutive supported swings, at least 15% loss, no large rebounds and R² of at least 0.90. Local rates spanning more than 30% of their median, or an amplitude-resolved stretch lacking a defensible fit, prevent a pooled rate. No line is fitted through a break. For ruler motion the uncertainty screen replaces magnetic noise in the amplitude checks.

## Export and interpretation

The [preprocessing ZIP](M8_PREPROCESSING.md) still contains the original CSV. In `processed.csv`, `motion_section` maps retained magnetic support to `recovery.sections` in the manifest. Zero means excluded. `magnetic_turn` identifies the observed extrema. The manifest lists the exact turn rows, omitted counts, separate magnetic and mechanical sections, envelope limits, decision rules and current sample revision when applicable. Rows are zero-based. The UI shows inclusive endpoints. Manifest stops are exclusive. A changed source, revision or decision requires refreshing the view before download.

These are software screening thresholds. The [validation record](../../VALIDATION.md) covers controlled fixtures and existing archives. Neither recovered diagnostics nor conditional estimates establish physical measurement accuracy.
