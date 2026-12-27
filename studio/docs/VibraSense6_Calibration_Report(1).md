# VibraSense 6.0 | Adaptive simulation and calibration study

**Development status:** 10 December 2026. Engineering prototype, not a calibrated commercial instrument. All new liquid-property cases and fault campaigns below are simulated. The original water logs are the real experimental anchor. The V5.0 Arduino protocol, raw-data preservation, temperature sensor and LCD are retained unchanged.

## 1. Evidence and problem statement

The earlier water experiments produced a mean magnetic decay index of 0.47468 /s (four numerical trials, sample CV 11.84%) and 0.32253 /s (three numerical trials, CV 5.11%) in the two batches. Frequency was much more repeatable: 1.37945 Hz and 1.36540 Hz respectively. The operator moved the initial position farther from the sensor in batch 2. Both batches were water, and actual physical stretch and temperature were not documented. Thus the 32% change in decay index cannot be interpreted as a viscosity change. The second batch final waveform had max absolute field 14,206 counts. None of these older captures established a valid held-reference calibration. Retain the batches separately.

V5.0 addressed hardware acquisition with independent resting and held-stretch references and buffered, numbered, checksummed raw acquisition. V6.0 extends the physical inverse model and fault handling, retaining that protocol. The source fit in `model/water_fit.json` uses a normalized linear/quadratic/Coulomb response to the second water batch final trace: natural angular frequency 8.724845 rad/s, linear loss 0.176724 /s, normalized quadratic coefficient 0.091265, friction acceleration in normalized coordinates 0.341084 /s^2, magnetic curvature 0.349220. Weighted residual 0.057997 normalized signal units. Fitted values are conditional, not independently measured apparatus parameters. The reference temperature was assumed 25 C; release distance was unknown. `validation/reference_learning/legacy_water_sensitivity.csv` studies seven possible reference stretches 10-40 mm at 20/25/30 C. At assumed 25 mm and 25 C, 99/144 scenarios explain the reference under the selected thresholds, best score 0.52174. This is useful constraint evidence but cannot uniquely identify the mechanics. No automatic physical reference profile is created from it.

## 2. Fluid-property coverage

| Family | Formulations/grades | Conditions | Property basis |
|---|---:|---:|---|
| Glycerol-water | 201 | 804 | 0-100 mass % by 0.5%, at 15/20/25/30 C; viscosity and density correlations |
| Sucrose-water | 130 | 130 | 0.5-65 mass % by 0.5%, at 20 C; tabulated properties interpolated |
| Silicone oils | 20 | 20 | Typical grades at 25 C; approximate properties, not product certification |
| Total formulations/grades | 351 | 954 | Includes water once as the zero-glycerol formulation |
| Generic Newtonian states | -- | 288 | 32 log-spaced viscosities x 9 densities; no physical sample identity |
| All property conditions | -- | 1,242 | Used in offline sweep |

These are 351 composition/grade variants, not 351 unique chemicals or real samples. Property correlations and interpolation are not certificates. Runtime unknowns do not use the catalog as a fluid-identity prior. Inversion supports 0.3-10,000 cP and measured density 700-1500 kg/m^3; hypothetical density errors in the ensemble extend actual density beyond these input limits. Temperature is recorded; viscosity is inferred at that temperature, not converted to a standard temperature for an unknown liquid. The water reference uses the appropriate correlation only at 15-30 C.

## 3. Physics model

Use displacement x measured from the immersed equilibrium, velocity v=dx/dt, and a representative sphere of radius r. The equation of motion is:

    m_e * x'' + k*x + k3*x^3 + c0*v + Fc*sign(v) + FD + FH = 0
    V = 4*pi*r^3/3; m_e = m0 + CA*rho*V
    Re = 2*rho*r*abs(v)/mu
    FD = 0.5*rho*Cd*pi*r^2*v*abs(v) * drag_factor

The static buoyancy/gravity offset is absorbed by fresh equilibrium measurement (for linear stiffness and a fully submerged fixed volume, the shift on immersion is -rho*V*g/k in downward-positive coordinates, neglecting air buoyancy). Added mass is varied independently. The low-Re Stokes limit is FD=6*pi*mu*r*v times drag_factor. One drag option uses Schiller-Naumann: Cd=(24/Re)*(1+0.15*Re^0.687) up to Re=1000, then Cd=0.44. The second is the continuous Clift-Gauvin correlation: Cd=(24/Re)*(1+0.15*Re^0.687)+0.42/(1+42500/Re^1.16). Both are steady sphere approximations, extrapolated here only as reduced-order hypotheses for the moving assembly. The multiplier represents unresolved geometry, confinement and effective drag; it is not an exact wall correction.

Spring nonlinear stiffness k3=k*eta/(0.035 m)^2, where eta is a dimensionless scenario coefficient. Coulomb friction includes stick/slip and turning-point event handling; dry linear loss c0 is distinct from liquid drag. Reduced-order history sensitivity uses cH=h*6*pi*mu*r^2*sqrt(rho*omega/(2*mu)), with omega=sqrt(k/m_e), and memory state dz/dt=(v-z)/tau; FH=cH*((1-f)*v+f*z). This is an approximate frequency-informed memory term, not an exact Basset history integral, turbulence/wake CFD, or a full finite-vessel model. The real assembly may deviate from a sphere. Non-Newtonian, viscoelastic, free-surface, bubble, contact and complex rotation effects are not reliably inverted; reject incompatible signals. Density and actual stretch must be supplied. High-Re inertia/drag dependence makes low-viscosity inference intrinsically weak.

### 144 deterministic apparatus scenarios

41 original water-informed cases; 48 additional one-factor or drag-law cases; 32 independent joint stratified cases; 23 additional joint water-informed cases. Ranges are sensitivity bounds, not distributions or measured confidence intervals. The nominal W00 example uses k=7 N/m, dry effective mass 84.91 g, assumed radius 15 mm, added-mass coefficient 0.5, effective drag multiplier 2.1654, dry viscous coefficient 0.016251 N*s/m and friction 0.000784 N. These are model hypotheses.

| Varied parameter | Scenario support |
|---|---|
| Spring stiffness | 3-12 N/m |
| Dry effective mass | 55-104.8 g |
| Equivalent sphere radius | 6-22 mm |
| Entered stretch | 5-45 mm, explicit seven-level amplitude sweep |
| Stretch uncertainty | 0.9-1.1 multiplier |
| Density uncertainty | 0.95-1.05 multiplier |
| Added mass coefficient | 0-1 displaced-fluid mass |
| Effective drag multiplier | 0.6-15.86 |
| Dry viscous damping | 0-0.08 N*s/m |
| Dry Coulomb friction | 0-0.07 N |
| Cubic spring coefficient eta | -0.15 to 0.4 |
| History sensitivity h | 0-1 |
| Memory time | 25-200 ms |
| Initial velocity error | -0.06 to +0.06 m/s |

The actual joint samples are in `model/scenario_parameters.csv`. Not all Cartesian combinations are included. Arbitrary extreme combinations could be physically impossible. Measure the real k/m/r/clearances rather than assume these extremes are exhaustive.

## 4. Numerical and magnetic model

Time integration is RK4 with adaptive substeps limited by drag stiffness and relaxation time; Coulomb turning-point/sticking transitions are handled separately. Full offline catalog cross: 1242 x 144 = 178,848 trajectories; amplitude cross: 12 selected property states x 144 x 7 stretches = 12,096 additional trajectories. Total 190,944. The 15 s output traces have 25 ms spacing; base internal step is 5 ms or smaller. `sampled_waveforms.npz` retains every 64th normalized displacement record (2,984 total); the CSV stores features for every trajectory, not every raw waveform. `case_id` links them. Period, E5, peak Reynolds number and conditional speed are simulated, not measured.

Magnetic field is modeled separately from displacement. Rest and stretch define the normalized signal 0 and 1. Dipole-like response for u=x/A: S(u)=[(1-q*u)^(-3)-1]/[(1-q)^(-3)-1], with the linear limit at q=0. An alternate monotone quadratic response S(u)=u+q*u*(u-1) is used. The runtime screens 16 dipole curvatures (-0.65 to 0.70, including zero) and 4 quadratic curvatures; excludes poles/nonmonotone paths. Gain/offset/axis changes are partly absorbed by static references and noise-weighted XYZ fusion. This is not a calibrated full 3-D field map. Magnet strength is modeled as relative measured-count gain, not measured magnetic moment or material type; field orientation/axis variation and gain are independently stressed. The quality gate does not reconstruct clipped counts. The raw stream is always retained unchanged; only short missing runs and isolated spikes are repaired for analysis.

## 5. Adaptive inverse

For a valid unknown capture, solve the dynamics at actual entered density and stretch for 96 candidate dynamic viscosities x 144 scenarios = 13,824 trajectories. Each tests up to 20 magnetic response models x 9 timing offsets (-80 to +80 ms), or up to 2,488,320 comparison combinations, NOT additional integrations. Signed waveform RMSE over the first 2.3 s and log RMS amplitude residuals in eight windows through 15 s are combined into a deterministic score. Absolute bounds: early normalized RMSE <= 0.12+min(0.025,2*normalized_noise); envelope log RMS <=0.55. Relative score tolerance: 1.25 above best eligible fit. These are engineering heuristics, not a statistical confidence level. Distinct compatible bands and grid boundary flags are retained. A fit whose compatible upper/lower factor exceeds 1.5, touches boundary, or has separate bands is ambiguous. Known apparatus constraints filter discrete scenarios. Full unrestricted and conditional results are stored. Candidate ranking can incorporate cumulative known-reference RMS residuals without shrinking the compatibility set based on rank alone. A reference with known viscosity tests the same physics at that viscosity; multiple same-setup references intersect compatible scenarios. Joint inverse of two independent same-fluid runs intersects individually compatible (scenario, viscosity) cases and ranks using joint RMS. A common apparatus is an operator assumption; temperature/density consistency checked. Unknown measurement and reference ranking use no catalog identity prior.

Kinematic conversion: nu (cSt)=1000*mu (cP)/rho (kg/m^3); scenario density uncertainty is propagated conservatively. The output fields `dynamic_viscosity_cP` and `kinematic_viscosity_cSt` stay null and `calibrated=false`. Closest virtual candidates and compatible ranges are separately reported. Do not misinterpret the score, point candidate or sampled ranges as certified viscosity, a probability, or a complete uncertainty budget.

## 6. Verification results

### Numerical convergence

1,008 paired integrations (144 apparatus cases x 7 representative viscosities) compare 5 ms vs 2.5 ms base internal step. Max absolute normalized displacement difference 0.000691116 (0.0691% of initial stretch); median 0.00133%, 95th percentile 0.00664%. Largest positive step energy fraction observed in the full sweep 9.3255e-6 (~0.00093%). Numerical convergence is not physical model validation.

### Sensor fault campaign

4,800 generated 100 Hz XYZ recordings = 96 physics combinations x 50 single/joint sensor/error conditions. 2,304/2,304 cases designated hard rejects were rejected. This tests quality gates, not 4,800 viscosity inversions. Selected results:

| Condition | Cases | Outcome |
|---|---:|---|
| Clean | 96 | 96 allowed (5 warnings) |
| Weaker magnet signal (0.2x gain) | 96 | 96 allowed (5 warnings) |
| Reversed field / rotated axis / DC offset | 288 | 288 allowed (15 warnings) |
| Moderate noise / colored noise / mains interference / timing jitter | 384 | 384 allowed (20 warnings) |
| One or two missing samples | 192 | 192 allowed with repair warning |
| Isolated spike | 96 | 96 allowed with repair warning |
| Negative magnetic curvature | 96 | 52 allowed, 44 rejected |
| Different curvature across axes | 96 | 64 allowed, 32 rejected |
| Four combined mild fault conditions | 384 | 377 allowed with warnings, 7 rejected |
| Four combined hard fault conditions | 384 | 384 rejected |

Very weak signal, over-range fields, clipping, sustained discontinuity, overflow, long gaps, invalid sequence/status, moving hold, wrong timing, late re-excitation, missing reference information, no release, thermal drift, and truncated captures are screened. Severe lateral motion, large drift and wrong equilibrium were also rejected in these generated tests. Real sensor faults can differ; a pass is not a guarantee of correct viscosity. See `validation/sensor_stress_summary.csv` and `sensor_stress_results.csv`.

### Blind synthetic inverse study

36 synthetic unknown recordings: 12 in-family but new viscosities and capture conditions, 24 continuously perturbed unseen apparatus conditions. 31/36 yielded compatible ranges and all 31 contained the simulated true viscosity. Four were rejected by quality gates, one by model mismatch. All 31 compatible outputs were ambiguous. Median closest-candidate relative error 35.64%; median range ratio upper/lower 4,386.4. This exposes the ill-posed inverse problem; the broad ranges must not be hidden. No physical accuracy claim follows from this study.

### Synthetic reference learning and dual-amplitude study

Five synthetic unknowns were tested after six synthetic reference runs (water, 96.8 cP oil, 905.68 cP glycerol-like reference, at 15 and 35 mm). Independently supplied nominal geometry constraints retained 48 scenarios. Reference fit ranking improves point selection within this known forward-model family. Separate measurements of each unknown at 12 and 35 mm used the joint matcher. All the true values stayed compatible, but all ranges remained wide. Example point estimates:

| Simulated truth (cP) | Unrestricted single | Reference/geometry single | Reference/geometry joint |
|---:|---:|---:|---:|
| 4.7 | 2.408 | 3.734 | 4.166 |
| 42.7 | 19.332 | 26.860 | 41.643 |
| 349 | 334.282 | 334.282 | 334.282 |
| 887 | 1390.060 | 896.595 | 896.595 |
| 2300 | 2994.320 | 2155.115 | 2404.804 |

Median point error 48.76% unrestricted, 6.30% with reference/geometry, 4.22% joint. These five deliberately controlled synthetic examples are not experimental accuracy or an estimate of generalization performance; same physical family used in generating and fitting. Not every case improved strictly, and joint ranges did not narrow further in these five examples. E.g. 42.7 cP remains compatible with 0.3-610.89 cP. Real reference data and better independent geometry are needed. Do not install the synthetic reference profile as a real one.

### Software integration

19/19 final offline regression tests pass. The native GUI end-to-end test against the compiled V5 Arduino sketch with mock sensor hardware passed. It verifies handshake, reference capture, release, buffered acquisition, download, quality/viscosity output and raw archive. The final rerun fixed a test harness reader initialization race. Actual ESP32 target upload, sensor bus, LCD, DS18B20, real USB bridge, PySerial and Windows launch are not tested on the user's physical setup in this environment. No firmware/protocol change. `TEST_RESULTS_V6_REGRESSION.txt` and `GUI_TEST_RESULTS_V6.txt` retain the test evidence.

## 7. Recommended minimum experimental plan

Keep the complete fixed apparatus unchanged between trials; measure real k by slope of force-displacement, dry moving mass and effective spring contribution, actual probe dimensions and immersed extent, vessel inside diameter and clearance. Use a fixed ruler to measure stretch relative to the equilibrium in each fluid. Check the entire path below 18,000 counts. Record temperature and density independently. Use water at its measured temperature and at least one independently known Newtonian reference substantially above water viscosity; two safe stretches for each. Save the reference profile only for real valid captures. Use a third reference (e.g. known glycerol mixture or certified viscosity oil) as independent validation rather than tuning it into the profile. Compare against independently known reference viscosity at measured temperature, repeatability, bias and uncertainty. If still ambiguous, report the limitation and improve geometry/flow regime instead of forcing a result.

## 8. Source and provenance notes

- Cheng, N.-S. (2008), Formula for the viscosity of a glycerol-water mixture, Industrial & Engineering Chemistry Research, DOI: https://doi.org/10.1021/ie071349z. Used for glycerol/water viscosity and water reference.
- Volk, A. & Kahler, C. J. (2018), Density model for aqueous glycerol solutions, Experiments in Fluids, DOI: https://doi.org/10.1007/s00348-018-2527-y. Used within 15-30 C.
- Sucrose table (secondary reproduction citing ISCOTABLES, 7th ed.): https://www.lclane.net/text/sucrose.html . Log-viscosity and linear-density interpolation at 20 C. Approximate, not certified.
- Dow XIAMETER PMX-200 and DOWSIL 510 typical fluid grade data. Legacy V5 table and additional 5000/10000 cSt grades; SG x 1000 approximates density at 25 C, check manufacturer's current datasheet/actual sample. Catalog records provenance per row.
- Schiller-Naumann and Clift-Gauvin steady-sphere drag correlations; Stokes drag, added mass, classical oscillator and Coulomb friction. Approximate harmonic/relaxation history sensitivity; not claimed exact Basset force.
- Original user water records in `evidence/`. All other new fluid conditions, reference-learning examples and fault captures are simulations. Source code, seeds, generated tables, raw holdout examples, and validation logs are included in the complete package.
