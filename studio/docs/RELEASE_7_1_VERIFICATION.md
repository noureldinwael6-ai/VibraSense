# VibraSense Studio 7.1 - release assurance and physical acceptance

Date: 11 December 2026. Reviewed in a Linux build environment. This is **software-verified**, not a certified or fully hardware-validated physical viscometer.

## Release changes actually implemented

1. **Safer experimental review:** a rejected recording, damaged recording, or Demo/synthetic release cannot be manually promoted into a physical reference or measured viscosity. The historical raw CSV remains unchanged. A previously qualified physical trial can still be deselected and restored.
2. **Honest ruler validation:** checks performed at a point already included among calibration anchors are labeled in-sample, never independent evidence. Activation requires distinct, withheld current-geometry measurements; out-of-range or excessively strong magnetic vectors are rejected.
3. **Stricter viscosity provenance:** reference learning requires real known fluids, sufficient distinct fluid groups, compatible apparatus signatures and comparable *measured* release amplitudes. Inference rejects unknown samples with mismatched geometry, temperature, release, magnetic features, method or unqualified trials. Reference ranges are not a universal viscosity-accuracy guarantee.
4. **Defensive serial recovery:** tests exercise split-frame responses, checksum corruption/retry, incorrect sample numbering and immutable saved raw output. The controller refuses a conflicting COM takeover while a capture/download is in progress and clears stale status on disconnect.
5. **Useful diagnostics:** Overview's *Check instrument* reads real VS5/VS5.1 sensor state and explains QMC, DS18B20, LCD and calibration checks. Demo is identified as simulated, never as verified hardware.
6. **Guided operation:** retained five-release EQ -> STRETCH -> RECORD -> REVIEW workflow with LCD status hints, saved release displacement, and experiment resume after application restart (references must be captured afresh).
7. **Safer data lifecycle:** *Back up all data* exports a ZIP containing a SQLite snapshot, original experiment files and SHA-256 manifest. The local app launcher prevents two Studio processes editing the same database or competing for the same serial device.
8. **Windows packaging:** the V6 physics modules use package-relative imports, with PyInstaller submodule collection and a writable user-data location for Numba JIT cache. The first-run Windows launcher checks for Numba, prefers Python 3.12/3.11 and installs missing project dependencies.

## Software evidence

| Check | Status | What it actually validates |
|---|---|---|
| Python engineering and regression suite | PASS: **28/28** | 8 prior instrument tests, 16 scientific/release safeguards, 4 deliberately malformed/split serial protocol cases. |
| Frontend JavaScript syntax | PASS | `node --check web/app.js` |
| UI DOM smoke | PASS, 8 views | `node tests/render_smoke.cjs` |
| Chromium workflow | PASS, 14 screenshots, 0 JS errors | Real JS/HTML/CSS with FastAPI TestClient bridge, Demo capture, sensor, library, simulation, history, settings, self-test and resume. |
| Firmware source host C++ syntax | PASS | Mock Arduino compilation ONLY, NOT a real ESP32 firmware binary. |
| Local live server startup | PASS | `python start.py` launched, `/api/health` returned `7.1`, second simultaneous process blocked. |
| Source Python compilation | PASS | `python -m compileall -q app engines start.py` |
| Advanced inverse import | PASS | `engines.v6` imports and finds the preserved 144-scenario research model; scientific inversion remains ambiguity limited. |
| Archive data provenance | PASS | Original research ZIPs, historical 44-source library and seven original v6 Z anchors remain untouched. |

## Critical checks that CANNOT be completed without the user's Windows laptop and ESP32

- Confirm the ESP32 COM port appears and connects to actual firmware with `VS5` handshake. A serial owner such as Arduino Serial Monitor must release the Windows COM port first. The app will not silently kill it.
- Safely back up existing ESP32 flash/NVS (historical v6 anchors), then obtain approval before uploading revised firmware; test actual target compilation, I2C probe discovery, flash memory and timing.
- Verify QMC5883L at 0x0D, real fresh Bx/By/Bz, sustained capture frequency, field thresholds, no missing or duplicated samples, checksum download and USB recovery.
- Confirm DS18B20 on GPIO4 with a real 4.7-kOhm DATA-to-3V3 resistor, thermometer cross-check, correct status at disconnection and no temperature leakage from Demo.
- Confirm LCD1602's I2C address (0x27/0x3F) and safe logic-level voltages. ESP32 pins are not 5V tolerant; a 5V-powered LCD backpack can need a level shifter.
- Establish current-geometry ruler accuracy at independent distances. Do not reuse historical v6 90-165mm calibration unchanged after magnet/sensor placement modifications.
- Measure moving mass, ball radius, vessel clearance, actual spring stiffness (nominally 7 N/m), release amplitude and density. Verify at least five comparable repeats of each known fluid, with water, glycerin mixtures and opaque oil, and separate held-out physical references.
- Compile, launch and run a full EXE smoke test on Windows if distributing the optional PyInstaller executable. A build script is provided; no Windows executable was produced in this Linux environment.

## Releasing a physical viscosity result

Direct magnetic rate D is a **sensor-response descriptor**, not automatically mechanical beta. The V6 physics inverse returned broad viscosity compatibility sets for all accepted blind synthetic holdouts; this remains a research tool, not a certified measurement. Physical cP/cSt is eligible only when the local reference model is trained on independent real fluid standards, verified on held-out fluids, and the unknown experimental conditions are in scope. If any condition fails, the software returns a diagnostic or a research candidate instead of an unsupported number.

**Acceptance decision: released for further Windows + hardware commissioning, NOT certified for accurate physical viscosity measurement.**
