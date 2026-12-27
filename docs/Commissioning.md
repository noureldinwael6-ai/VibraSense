# Unified M8 · installation and bench checks

The bundled sketch targets ESP32 Dev Module, GPIO 21 SDA, 22 SCL and 4 for the temperature probe. Check the actual board and circuit diagram before connecting. The firmware package check is offline. There is no automatic flash. The PC screen supplies the automatic release cue. The LCD points you to the PC.

With the sensor below the vessel, check the measured bottom gap and the nearest magnet distance throughout travel. Establish equilibrium with the installed mass, measure the initial stretch independently, and keep full immersion and clearance at both extremes. Record orientation and mount in the apparatus profile. Recheck the ruler after any change. Keep a high count warning separate from overflow or a digital rail.

The earlier checklist below gives the physical validation steps. Preliminary estimates and similarity labels are for screening. Verify accuracy and fluid identity independently.

# Hardware commissioning and physical validation — do this on the real Windows PC

**M7 commissioning record remains open.** Record operator, date, board identity, firmware build, wiring, setup ID, sensor orientation, reference instruments and raw export names. The ESP32 Dev Module target compiled with an AVR compatibility warning for LiquidCrystal I2C. Verify the display on the bench. No upload was performed.

1. With power off, verify the actual chip and wiring against the project design. The GY-273 label alone cannot identify QMC5883L at 0x0D. An HMC5883L at 0x1E needs different support. Confirm the 3.3 V supply, common ground, existing 100 nF decoupling, external DS18B20 power and pull-up. Check LCD1602 at 0x27 or 0x3F and bidirectional level shifting for 5 V pull-ups before powering.
2. Confirm the existing firmware with the operator. Connect at 115200 baud and record HELLO, capabilities, the read-only self-test and any stored buffer. Stop for a protocol mismatch such as VS1. Recover outstanding buffers before a new run. Retain an original raw serial transcript with operator approval for later transport tests.
3. Check READY, mode, trial number, ZERO, hold and save, wait, release, capture, download, analysis and accepted or retest prompts against the PC on capable firmware. Verify fallback on older firmware. Permit a qualified estimate only after independent validation. Withhold viscosity otherwise.
4. Check per-tick XYZ counts, fresh flags, measured rate, gaps, jitter, overrun, overflow, block checks and both temperatures in the export. Check a deliberate software stop and reconnect on a dispensable run, with power maintained. A USB bridge may reset on open. Confirm the actual behavior before depending on recovery.

**Current wiring**: ESP32 Dev Module, QMC5883L-compatible GY-273, SDA=GPIO21, SCL=GPIO22, DS18B20 DATA=GPIO4 with 4.7kΩ to 3.3V, VDD=3.3V, common GND; LCD1602 backpack shares 21/22 after confirming safe electrical levels. Spring k nominal 7 N/m; the actual moving mass, effective sphere radius and submerged volume must be measured rather than guessed.

**Electrical first:** verify the LCD backpack does not pull SDA/SCL to 5 V on the ESP32/QMC side. Confirm correct data-capable USB cable, USB driver, COM port, correct Arduino board and board flash capacity. No high-current peripheral directly off an ESP32 signal pin. Never erase the board's flash/NVS or change firmware until backup and explicit operator approval.

**Device connection:** close Arduino Serial Monitor/Plotter before use. In VibraSense select COM and Connect. For the VS5/VS5.1 serial protocol, `HELLO` should identify QMC5883L and firmware version; check displayed sensor/lcd flags. Firmware 5.1 supports the new guided UI `UI` states and additional LCD carousel pages; original V5 has core capture protocol but not these extras.

**Sensor tests:** place the magnet at three known static ruler Z positions with the actual spring/ball geometry. Record Bx/By/Bz means, SD, field-range warnings, estimated Z, and withheld ruler errors. Change the magnetic gap while keeping target orientation fixed, ensuring all axes stay below the 18k-count advisory across the full travel. The old v6 anchor curve needs independent verification if you changed magnets or sensor orientation. A 100 nF bypass capacitor improves VDD noise, but not geometric nonuniqueness, saturation or stray fields.

**Temperature:** measure DS18B20 side by side with a known thermometer in water; allow equilibration. If reading missing, check the pull-up resistor, GPIO4, three-wire VDD/DATA/GND, device CRC and firmware. DS18B20 can report disconnected (-127°C) or startup 85°C: these are invalid, never silently converted into viscosity temperature.

**LCD:** verify READY, TEST, CALIBRATION, ZERO, HOLD, RELEASE, REVIEW, RETEST and approved-result carousel states. Verify 16x2 fits and cycles without blocking high-rate magnetic acquisition. Older V5 LCD won't support `UI` commands; the software must say so.

**Mechanical:** weigh everything moving together including sphere/magnet/support. Measure sphere/effective moving radius, vessel internal diameter, immersion depth, clearance and actual spring stiffness by known load vs extension. Check the ball never touches vessel bottom/walls or exits liquid. Record whether spring and probe are fully immersed.

**Five-trial test.** Record air separately. For water at measured temperature and density, consider 12 mm first if clearance, immersion, signal and field permit. Check 4 mm only with sufficient signal. Verify the full path before any large stroke. Save equilibrium for every release. In enhanced mode also measure −A and the return to equilibrium before +A. Hold quietly, start while holding and release gently once on cue. Preserve rejected trials, reasons and any partial transfers. Obtain five accepted releases at one condition. Check a different amplitude as a new condition. Compare temperatures with an independent thermometer and verify the observed quiet tail.

**Viscosity calibration:** use several independent known-viscosity Newtonian liquids with documented reference viscosities at measured temperatures. The app requires ≥4 distinct known-fluid samples for fitted cross-validation; reserve an additional independent fluid for final accuracy checks. Avoid synthetic training. Compare estimated cP/cSt with independently known standards; report error, sample SD/CV, temperature and density uncertainties, and failure flags. If ambiguous, do not force a number.

**Physical acceptance documentation:** For each test, save device firmware ID, COM, release geometry, sensor gap, actual k, mass, radius, temperature, density, raw CSV, flags, measured calibration model version, user action and time. Software tests alone are not evidence that physical viscosity accuracy is within any specification.

## Independent sign-off

Before collecting results, document the intended viscosity and temperature range, acceptable bias, precision, interval coverage and failure rate. Sign and date each check. Record the measured fresh-sample rate, checksum failures and recovery results. Repeat dry and water controls across days and confirm the field stays in range over the entire safe stroke. Reserve ruler positions and separate liquid batches for holdout. Use traceable intermediate and high Newtonian standards, then blinded glycerin mixtures, oils or additional standards at measured temperature and density. Keep the answers hidden until the model revision and predictions are frozen.

For each condition retain the raw backup, reference uncertainty, predicted interval or reason for withholding, number attempted, accepted and rejected, signed and absolute error, repeat SD and CV, interval coverage, failure rate and setup and revision IDs. Include uncertainty from geometry, density, temperature and the references. Follow [M3 calibration](M3_CALIBRATION.md) for the separation and rollback rules. Withhold claims for any untested or failed range. A software replay cannot close these checks.
