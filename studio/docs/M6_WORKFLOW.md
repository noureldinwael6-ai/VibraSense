# Guided experiments and release reports

Use the Windows launcher in the workspace root. The screen opens in **Guided** on first use. The **Advanced** switch is stored in this browser. On a phone-sized display, **Menu** opens the navigation. Use Tab to move between controls, Enter to activate a button and Escape to close a dialog or menu.

## First practice run

1. Choose **Connect & check → Try Demo instead**. The banner marks all readings synthetic. Use **Run self-test** to explore diagnostics.
2. Choose **Start a practice test**. Name the sample, enter 1000 kg/m³ as a practice density and keep the 12 mm planned distance. Choose **Continue to equilibrium**.
3. Follow the illustrations. Zero is the resting position. For enhanced references, move up to −A first, hold, then return to rest. The final +A hold is below rest. Enter the magnitude of each measured distance in mm. Demo fills in the planned distance.
4. Choose **Start capture** and follow the release cue. Review the trace. Repeat from equilibrium until the counter reads 5/5. Rejected attempts retain their reason and raw data. A retry starts at rest.
5. Open **Results & analysis**, select the sample and read the release report. Practice contributes zero accepted physical trials. Use **Export ZIP** for a portable copy.

If Studio closes, reopen it and use **Experiments & exports → Continue**. Fresh static references are required before another capture. During a capture, leave the board powered. If a download fails, check the saved buffer and use **Recover last buffer** before starting a new run. Preserve any partial transfer. **Stop and keep data** preserves available evidence and the reason for stopping.

## Preparing a physical campaign

Complete the [hardware checklist](HARDWARE_CHECKLIST.md) and [calibration procedure](M3_CALIBRATION.md) with independent references. Switch away from Demo, choose the serial port and run the instrument check. Review the live ribbon. The time shown is the age of the most recent device status at the host. Temperature is suppressed during conversion, when invalid, during capture, or when the status is stale. Verify the probe independently.

Measure the setup in **Calibration hub**. Confirm the assembly, ruler origin, immersion, clearance and magnetic response throughout travel. Verify the position model before using displacement. Direct magnetic analysis is the default. Take dry and known-fluid runs on the same assembly. Enter independent density and its uncertainty, plus viscosity and source for each standard at the relevant temperature. Keep different strokes, batches and conditions separate. Register the campaigns, reserve independent fluids and blind samples, review each holdout and approve a passing revision explicitly. Register a new unknown as diagnostic before evaluating it.

**Advanced** adds method and run length controls in the sample form. Three releases are a pilot. Five is the default. Seven extends the run. A nondefault choice remains visible when switching back to Guided. The ESP32 targets 100 Hz. The achieved rate comes from the raw capture. POST firmware supports 10, 15 and 20 seconds. NEG firmware enables an additional negative reference. The diagrams show directions and are schematic.

## Reviewing the evidence

- **Compare models** runs a local preview. Select a raw, unfiltered or smoothed view to inspect the effect of processing. The filter selector changes the display. Quality masks, the original raw file and trial decisions stay intact. Full or Research analysis can be cancelled.
- **AI scientist** opens the explanation for a specific result. Use **Explain my result** or enter a question. Local rules work without Ollama. See the [assistant guide](M5_ASSISTANT.md) for the optional model. Advanced shows the evidence identifiers.
- **Simulation studio** contains the original teaching model and the scientific digital twin. Use the 2D section or 3D orbit for the same calculated trajectory. Simulation cannot count as a measured release.
- The release table lists feature-specific counts, means, sample standard deviations and coefficients of variation. A dash indicates insufficient or unavailable data. The [model record](../../PHYSICS_MODEL.md) explains eligibility. The empirical estimate is checked against the active revision when you open or export the sample. Preserve the export for that revision before changing calibration.
- The ZIP contains a printable `report.html`, `result.csv`, `trial_features.csv`, `repeatability.csv`, `experiment_summary.json`, available raw recordings, processed files and transfer evidence. Check hashes against the files inside the ZIP. Use **Settings & help** for full profile backup. Follow [START HERE](../../START%20HERE.md) to restore to a separate profile.

[Overview](../../evidence/m6/01-overview.png) · [Negative hold](../../evidence/m6/02-reference.png) · [Practice report](../../evidence/m6/03-report.png) · [Mobile](../../evidence/m6/04-mobile.png)
