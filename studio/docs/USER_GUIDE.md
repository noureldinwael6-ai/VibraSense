# VibraSense guided user manual

## Compare a release with the M2 models

Select **Compare models** from review, or open a saved trial in **Experiments & exports** and select **Replay traces → Compare models**. For a software-only exercise select **Explore synthetic case 11001**. The header identifies the input and shows the first 12 characters of the capture hash.

1. **Quick preview** runs automatically. Inspect the unedited XYZ signal, the original projection and the processed response. Missing data break the original line. The processed line can bridge at most two missing ticks between good observations. Check the E5 availability, frequency and diagnostic reasons before continuing.
2. **Full analysis** adds conditional inversions. A dash indicates that the method has no candidate or no applicable range. Expand Details to inspect fit errors, flags and assumptions. Select the method above the loss plot. Regions below the horizontal threshold are compatible. A range reaching the edge of the grid is open to values outside the search. A low minimum alone cannot distinguish those solutions.
3. **Research methods** adds alternate diagnostics, synthetic priors, the no-history comparison and V6 for sufficiently long recordings. The computer may need time on the first run. Cancel at any point. Closing an active comparison also requests cancellation.
4. **Download analysis JSON** preserves the ticks, timing provenance, masks, parameters, model losses and results. **Save plots** downloads SVG plots. Saved trial comparisons are included in the experiment ZIP under the trial's analysis_m2 folder. Standalone replay results live in replay_analysis in the selected profile. No comparison changes a trial's acceptance or sends viscosity to the LCD.

### Optional physical inputs

Leave the profile field empty when dimensions or independently fitted coefficients are unknown. To supply a complete profile, paste a JSON object. Its fields are listed below. The software checks internal consistency. The operator remains responsible for traceable measurements.

| Fields | Meaning |
|---|---|
| setup_id, evidence, orientation | Recorded apparatus ID, evidence record name and physical orientation |
| mass_kg, k_Nm, radius_m, vessel_radius_m | Moving mass, measured stiffness in N/m, effective sphere radius and vessel radius in metres |
| rod_length_m, rod_radius_m, fill_m, wet_magnet_radius_m | Wet dimensions in metres. Check actual clearance throughout travel. The reduced model represents wet magnet effects through effective geometry and fitted drag |
| calibration_id, c0_Nsm, coulomb_N, cubic_Nm3 | Independent calibration ID, dry viscous coefficient in N·s/m, dry friction in N and cubic stiffness in N/m³ |
| steady_scale, history_scale, added_scale, end_wall_factor, curvature, cubic_sensor | Dimensionless fitted scales and sensor coefficients. The added term is half the displaced fluid mass times added_scale |

Alternatively supply the first three rows and set `fit_references` to true. Select one independently accepted representative release per known liquid, at least three distinct standards with the same setup, similar temperature and the same stroke. The continuous fit needs the negative reference for each. Selected references affect only the current analysis. Reference weighting can also run without the geometry fit.

The envelope diagnostic additionally requires `linear_position_verified` set to true and a `position_evidence` record identifier. Only use these when you have established position proportionality independently. The Stokes comparison requires an independently measured `dry_reference_id` and restrictive flow and geometry conditions. All such estimates remain conditional.

The Core and Twin wave banks read verified members from VibraSense_Mathematical_Laboratory_Core.zip and VibraSense_Digital_Twin_Complete_Model.zip in the bundled Windows/research folder. To use the original archives instead, set `VIBRASENSE_RESEARCH_DIR` to the folder containing those archives before launch. Missing assets disable the affected comparisons with a reason. No downloads are performed.

## 1. Initial setup

Extract the full ZIP, start from `Start VibraSense.bat` in the root directory (Windows x64 runtime included), and wait for the browser window. On **Overview**, click Connect ESP32 and select COM. A **Demo** button is available for practice; its recordings cannot train physical calibration. Check that the QMC (0x0D), DS18B20 (GPIO4), and LCD1602 are detected before starting real liquid experiments. If the COM port is busy, close Serial Monitor/Plotter or stop an upload, and reconnect; the app will not force-kill another process.

## 2. Guided measurements

Choose **Test unknown fluid**, enter a sample name and independently measured density (kg/m³). Five accepted releases are the default. Direct magnetic mode is the recommended method, so ruler-calibrated Z is optional here. Choose displacement mode only after verifying the Z model against independent ruler coordinates.

Use the experiment selector to change to dry/control, known or blind. Record air as its own baseline. Use a coded name for a blind sample and keep the answer out of the training set. Provide independent density and, where available, its uncertainty in kg/m³. A thermometer entry provides context only. Each physical liquid release needs valid before and after probe readings.

**Set equilibrium.** With the probe at its true submerged equilibrium, hold it still for about one second. The firmware stores a static raw XYZ reference with noise statistics. If the ball is still moving, wait until the firmware returns a valid stable snapshot; the program does not treat a moving instantaneous position as a good equilibrium.

**Measure the stroke.** Check clearance, immersion and the entire path first. Keep every axis below 18,000 counts. Consider 12 mm first, 4 mm with enough signal, and 30 mm or more only after checking the larger travel. Use a ruler or jig. The planned stroke only defines the condition. Measure the actual hold every time.

**Save the references.** In standard mode, hold at +A for at least one second and save the measured distance. In enhanced mode, first hold at −A and enter its positive magnitude. Save the negative reference, return to equilibrium and confirm the settled position. Then hold at the same magnitude on the positive side and save +A. Firmware support controls the available options.

**Start and release.** Press Start while holding. Wait for “Release now” on the PC or supported display. Release gently once, without pushing. Keep clear through the complete decay and automatic download. The default post-release time is 20 seconds. Shorter supported windows can miss the relaxation tail. The sample target stays at 100 Hz. Review the actual fresh rate and timing diagnostics afterward.

**Stop and recover.** Stop saves available evidence and disqualifies this attempt. After a lost connection keep the board powered, reconnect on the same port, then use Experiments & exports → Continue → Recover last buffer. A reboot may lose the board buffer. Use Export received data for partial records. A recording with no matching host references stays diagnostic. Back, reconnect and a new trial require fresh equilibrium. Start a new sample after changing conditions. Use Replay for separate raw XYZ and available processed traces.

**Review and repeat.** Review signal quality, peak field, sample rate, frequency/period, D/E5 and available conditional damping/velocity. Keep five accepted physical trials. Bad data are stored with explanations; fix the setup and repeat when necessary.

**Viscosity outcome.** A real calibrated cP/cSt estimate is possible only when the known-fluid calibration model has been independently validated across other fluids. Otherwise the app transparently reports unavailable and offers simulation-only research results separately.

## 3. Known fluid calibrations

Choose **Calibrate with fluids**, supply source-backed reference viscosity in cP at measured temperature, measured density and actual fluid identification. Repeat the complete release wizard five times. Do this for **multiple distinct** known fluids. The program aggregates all physical fluids in the *same apparatus ID*, fits a regularized model, and uses leave-one-fluid-out validation to test its ability to generalize. Several repeats of only water do not count as several distinct known fluids.

## 4. Sensor/distance calibration

Open **Sensors & distance**. Here you see raw Bx/By/Bz and live estimated Z, with a warning if the active magnetic calibration is not physically verified. Enter known ruler Z, click Capture, then choose Verify accuracy (held out) or Add new measured anchor. The original historical profile is never overwritten. Click **Find matching old calibrations** to use all archived measured geometry sessions as reference candidates; then verify the proposed geometry with at least two separate ruler positions before activating any revised model. See **Calibration library** for source provenance and candidate version management.

## 5. Simulation and history

**Simulation studio** demonstrates k=7 N/m spring physics, velocity, acceleration, energy and drag. The motion is simulated, not measured. CFD screenshots remain contextual images. The optional V6 inverse is a research compatibility matcher and may return broad/ambiguous ranges; do not report it as a measured viscosity. **Experiments & exports** includes original raw CSV, timestamps, metadata and quality flags. **Settings & help** includes sensor wiring, glossary, apparatus geometry and backup.

## Essential meanings

- **Equilibrium**: the rest configuration for the fully immersed spring–sphere assembly.
- **Stretch**: actual initial displacement relative to equilibrium, measured with a ruler.
- **Bx/By/Bz**: magnetic field components in raw sensor counts, not position or μT.
- **Magnetic D (s⁻¹)**: descriptive decay of the sensed field; not automatically mechanical damping β.
- **ωd (rad/s)**: damped oscillation angular frequency, only if a qualified oscillation exists.
- **ρ (kg/m³)**: density you provide; needed for hydrodynamics and cSt.
- **μ (cP)**: dynamic viscosity, must be calibrated against physical standards to claim a measurement.
- **ν (cSt)**: μ/ρ in the proper units; `ν = 1000×μ(cP)/ρ(kg/m³)`.

If a warning reports invalid acquisition, saturation, missing temperature, incompatible geometry or no qualified decay, the app should not invent a viscosity value. Keep the raw export and correct the physical problem.
