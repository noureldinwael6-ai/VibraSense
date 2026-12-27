# VibraSense Studio · Windows x64

## Start here

Extract the whole ZIP, open **Codex last version** and run **Start VibraSense.bat**. Keep the console open. Existing users on this PC can use the same launcher at the top of the checkout. Make a backup from **Analysis & library → Full archives** before a new experiment.

- **Calibration** records a named reference fluid. **Test fluid** records a blind sample. Connect the instrument when ready. Select the apparatus actually in use, enter the density and its uncertainty, and choose 2–12 releases. Three is recommended. Studio reads temperature automatically. It checks the saved 60 g apparatus, sensor settings, temperature and recorded motion before comparing with water, sunflower oil and SAE 50. Update the apparatus if the physical geometry changes.
- Press **Set equilibrium** with the ball hanging freely. Wait for equilibrium to be saved. Pull down 30 mm from rest, hold the ball at the measured mark and press **Set initial stretch**. Keep holding. Press **Record release** and wait for **Release now** before letting go without pushing. For a hands-free cue, select the automatic option before saving the stretch. Studio records continuously. Use **Prepare next release** for repeats. Name and review each saved attempt. Excluded recordings remain in the archive. For a calibration, add an independent reference valid at the displayed mean probe temperature after the group locks.
- **Water-like results** use the median of matched late axial decay fits against C2 and C5. Inspect the frequency and window warnings. The pure water value at the probe temperature is a separate comparison. The method cannot identify a liquid or certify viscosity. Opening an eligible older session rechecks its raw files and shows a separate reanalysis above the original locked result.
- **Analysis & library** reopens saved sessions, compares up to four named trials and exports raw evidence and model comparisons. The nearest real calibration appears first at its own temperature and density. Models use sample density for cSt and are sorted by absolute percentage difference from reference cP. Agreement cannot verify accuracy or identify a fluid. Interpolation requires a compatible bracket. Sunflower and SAE 50 reference properties are provisional. Automated numerical checks work locally. The optional local language model selects explanations when available.
- **Simulation** offers virtual experiments and the 3D twin. **Help & equations** explains the steps, units and limitations. **More tools** contains the earlier workspaces.

## Original Exhibition workflow

1. Extract the complete ZIP to a local folder with write access. Close older Studio sessions after saving or recovering pending recordings. Start **Start VibraSense.bat** at the top level and keep its console open.
2. Before a live run, use **More tools → Experiments & exports** to make a backup. The default profile is %LOCALAPPDATA%\VibraSenseCodex. The distribution contains no operator database. Keep the whole backup, including the raw files.
3. Select **More tools → Exhibition**. Choose **Check known sample** to compare a reference after prediction, or **Test unknown** for a blind code. Select **Open replay** for historical diagnostics with no instrument. On a different PC, use the private kit's exported inputs if available. Replay does not create training data.
4. Confirm bottom-mounted geometry, unobstructed travel, sensor range, device identity, a stable temperature and fresh density measured independently at that temperature. Record the bottle, revision and operator. Use three releases unless oscillation justifies a pair. Set an attempt limit before starting. The first eligible group is final.
5. Connect from Studio only when the board is safe to reset. Check the board is idle with no unsaved buffer. Start with the sphere at rest. Confirm the measured mark. On the PC prompt pull down 30 mm, hold until asked, then release without pushing. Wait for the save. Keep the instrument powered through transfer. Record any contact. Confirm each free release separately or keep the excluded attempt.
6. Open the saved session to continue or export. Review the signed trace, timing, fit and residuals. An unresolved result may need a fresh session. Record an independent reference only after the group is locked. An oil bottle label is not a certificate. A reference entered at another temperature is not automatically corrected.
7. Export the experiment ZIP. It includes raw CSV, the recorded evidence, group JSON, spreadsheet CSV and HTML report. Keep a separate backup. Never send the private replay file or profile when sharing the software.

## Reading the result

Research values are not certified measurements. No physical accuracy claim is made. cSt = 1000 × cP / density in kg/m³ at the same temperature. The displayed simulation band omits physical bias. Density sensitivity reruns the inversion. Never substitute a guessed density. The 30 mm ruler mark is not a continuous position calibration. Speed requires an independent calibrated position series. Recheck the dry resonance and operating stiffness before using mechanical coefficients.

Use exact water and sunflower batches and CPC Superex 1000 SAE 50. Confirm opacity and include a separate glycerin experiment if the brief requires it. Keep blind and control releases disjoint. The virtual 8, 15 and 17 condition studies cannot supply missing physical standards.

## Advanced simulations

Choose Guided → Exhibition → Simulation. Leave **Full sensor waveform** selected for a three-release trial. Choose a fitted rig to sample the joint spread of recorded features, or choose a tabulated material to use its own density and temperature. The temperature option interpolates log viscosity and density only within that material’s table. Use the slider for manual targets. Measurement noise and thermometer uncertainty are separate. The indicated temperature alone does not change the liquid.

Choose **Experiment** for a panel. Each seed selects one setup. Reuse the seed for comparisons and reserve different seeds and setups for testing. Panels supply their own parameters. The shifted rig runs anywhere. The separate 12-case residual challenge and recorded overlay require private files on the original PC. Synthetic faults and guided returns never create physical evidence. Compare error with the fraction withheld. An outside-range challenge can fool the estimator. No virtual score verifies a measurement.

**Stop** requests cancellation during generation or fitting. **Export JSON** saves the configuration, model identifiers, prediction, first preview, diagnostic weights and scores. Use **Repeat an exported simulation** to load settings. Run again to recompute. Modes 8, 15 and 17 use virtual fitted losses only. Mode 17 requires 630 calibration releases before the separate query.

Use sensitivity analysis on a waveform estimate or a locked group to test assumptions. Enter log-scale percentages for the effects on fitted loss or reference viscosity, with density and thermal slopes in the indicated units. Zero omits a contribution. The percentile summary covers retained draws only. It is separate from the simulated residual band and cannot certify physical accuracy.

During acquisition, **PC delay** indicates a slow transfer or storage gap. Keep Studio connected until the journal finishes. Postpone large file copies and other disk-heavy jobs. Use the saved raw packet and timing checks before interpreting a trace. A delayed host does not alter device timestamps.

### Windows capture and restart

When you press Stop, Studio first asks the controller to freeze the recording. Wait until the save finishes. For a confirmed manual stop with at most one packet left, the last packet uses the same write-through path as the live data. Studio then checks the log and synchronizes the full database index and stop record together. The archive checks still run before the final acknowledgment. A slow disk can delay this process. Keep the controller powered and connected.

On Windows the receiver requests the multimedia Capture scheduling profile for its own worker when available. If disk writes slow down and the board has no backlog, Studio lets samples accumulate briefly to reduce the number of separate writes. It drains queued blocks immediately. The recording metadata includes the scheduler used and timing statistics. When Windows delays a write, leave Studio connected until the transfer finishes. Avoid extra disk activity when possible.

Studio reserves a 4 MiB write-through log for each active capture on supported local Windows volumes. Each packet must reach the log and the live SQLite index before the PC advances its acknowledgment. Unsupported storage retains full synchronous SQLite commits. When a transfer pauses, keep the board powered, leave the complete recording folder intact (including .vslog and SQLite sidecars), and resume the same recording. Studio checks the recording identity and packet sequence before replaying a missing index tail. A damaged or conflicting log blocks automatic resume. Preserve the folder for recovery. After a normal handoff, the complete SQLite journal replaces the temporary packet log.

## Compatibility and recovery

Firmware is unchanged. The approved source, VS5.1 image and uploader are in Firmware. Do not flash automatically. Check the exact board, pin levels, DS18B20 and LCD first. The PC remains authoritative for analysis. The LCD library warns about its target architecture. Physical LCD, memory and serial timing checks are pending.

To roll back, stop the app after transfer, retain a fresh backup, and launch the previous complete package against a restored copy of the earlier profile using --data-dir. Exhibition adds two event tables and a comparison registry on demand. It does not replace earlier measurements or calibrations. Never copy a running SQLite file alone.

Study 38 and Study 39 algorithms and fitted parameters derive from the operator-supplied VibraSense research. Rights remain with their respective owners. No public redistribution license is assumed. Keep models local. Dependency and firmware notices are bundled. Study 38 uses SHA-256 pinned data files without loading pickle, compiler output or training code. Ollama is optional. Only Studio performs the calculations.
