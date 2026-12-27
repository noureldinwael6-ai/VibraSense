# Scientific model, evidence, validation and limitations

## What each number actually represents

- **Raw Bx/By/Bz**: signed QMC sensor counts; not physical micotesla unless independently calibrated for QMC full-scale gain and environment.
- **Estimated Z (mm)**: 1-D inverse map for a *specific* moving magnet, orientation and fixed sensor. The historical seven-anchor model applies to its original 90–165 mm geometry; it is not unrestricted XYZ pose tracking.
- **Magnetic decay D (s⁻¹)**: descriptive rate estimated from the sensor response. For nonlinear dipole-like transfer, D is **not automatically mechanical β**. The application shows a conditional mechanical β only when the signal/model permits it.
- **E5 (s)**: an integral of squared normalized magnetic signal over the first 5 seconds after release. This is not mechanical energy and is not monotonic in viscosity across all flow regimes.
- **Frequency/period**: experimental response from qualified cycles; may be more repeatable than decay.
- **Velocity (m/s)**: physically meaningful only when displacement is ruler-verified and differentiated with noise checks. The default direct-magnetic mode cannot promise physical speed; LCD then shows that an additional Z calibration is needed.
- **Dynamic viscosity (cP)**: local reference-learned estimate only after four distinct physical standards, multiple good releases and leave-one-*fluid*-out validation; if unavailable, leave numeric output blank. 1 cP = 0.001 Pa·s.
- **Kinematic viscosity (cSt)**: ν(cSt) = 1000 μ(cP) / ρ(kg/m³) using measured density.

## Original research incorporated, preserved and not falsely pooled

- Historical axial 3-axis datasets from v4.2 (40 records), v7 (111), original Z-Stable v6 (7), and newer COM3 (3), plus scalar surveys, original source logs, position plans and mixed modeling/experimental tables. Index and source ZIP bytes are preserved. Only explicitly measured records can serve as physical calibration; combinations require demonstrated geometry compatibility and independent ruler tests.
- FINAL 4.0 includes magnetic period and guarded envelope/feature diagnostics. Its relative magnetic loss is not automatically mechanical damping.
- V5 ESP32 protocol uses timestamped buffered data, held and resting snapshots, checksummed transfer; VS5.1 firmware extension adds guided LCD pages while preserving V5 base commands.
- V6 physics uses numerical ODEs and nonlinear drag, added mass, friction, magnetic observation curvature, and scenario variation; it is a *reduced-order simulation*, not full transient CFD. The archive includes 190,944 modeled sweeps, a sensor fault campaign and blinded synthetic holdouts, none of which constitute measured reference liquids.

## Limits of inverse viscosity

The V6 validation summary reports 36 synthetic blind unknowns; 31 yielded compatible ranges, **all 31 were broad/ambiguous**. The median ratio of upper-to-lower compatible viscosity endpoints was >4,000. Five favorable synthetic reference-learning examples reduced median point error after reference selection and amplitude matching, but uncertainty bands remained wide. This app therefore shows virtual candidate/range results as research aids **not as validated viscosity**.

A linear spring–mass oscillator obeys m_eff ẍ + c ẋ + k x ≈ 0 under limiting conditions, but the submerged sphere can experience nonlinear inertia, wall/confinement drag, added mass, friction, spring nonlinearity, and history effects. Converting a magnetic decay proxy into a universal viscosity via Stokes drag is not justified at the high Reynolds numbers documented in the report (~9,045 nominal water example). The simulation uses a Clift–Gauvin sphere drag correlation, idealized added mass and smoothed dry friction. It is physically interpretable, not validated for the real probe/vessel.

## AI/ML used and constrained

- **Adaptive magnetic anomaly gates** (status/overflow, high field, noise, missing/gapped data, onset and drift) preserve original signed raw samples, annotate safe limited repairs, and reject unrecoverable faults.
- **Regularized cross-reference ML regression** learns μ from multiple physically recorded reference liquids using period, E5, magnetic decay, density and temperature. It requires independent fluid-group validation. It does not use synthetic catalog viscosities as measured training truth, and it cannot automatically correct sensor saturation or changed physical geometry.
- **Calibration session compatibility ranking** compares all measured historical XYZ models at a user-entered true ruler position, recommending possible matches without silently merging sessions. A single magnetic-vector match does not prove full model validity.
- **Physics-based conditional inverse** runs V6 simulations against recorded features with provenance, measures residuals and reports broad compatibility sets, not an invented confidence interval.

## Engineering validations performed in this environment

- Pure Python/API simulated-device software tests; 5-release session, raw archive, rejection of simulated training and physical-result LCD routing; archive preservation, independent magnetic model revision, physics basic energy behavior.
- C++ syntax check of extended firmware using intentionally minimal Arduino mock headers (**not** a real target ESP32 compile or electrical test).
- JavaScript syntax and eight page-template rendering smoke tests. A bridged Chromium browser walkthrough navigated 14 visual checkpoints with no JavaScript errors. Full on-device Windows and physical hardware validation remains outstanding.

The original V5/V6 reports and unmodified archive sources remain in `archives/` and `docs/` for scientific audit. The app needs real water/glycerol/oil experiments and independent standards before any physical accuracy claim.

## Studio 7.1 regression safeguards

Automatically rejected trials and synthetic Demo data cannot become physically accepted samples via manual review. Held-out ruler checks cannot be counted at training-anchor positions. Physical reference models also require compatible measured release amplitude, sensor mode, apparatus geometry, temperature and held-out-fluid performance. These gates are preventive software checks, not evidence of absolute viscosity accuracy. Full 7.1 results: `docs/RELEASE_7_1_VERIFICATION.md`.
