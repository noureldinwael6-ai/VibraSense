# Studio 7.1 release verification

**Experiment v2 · 17 December 2026.** See `../../VALIDATION.md` and `../../evidence/priority-v2/` for targeted release checks. The earlier Studio results below retain their original scope.

**M8.6B development source.** [27 waveform tests](../../evidence/m8/6b/waveform/final.log), [297 regressions](../../evidence/m8/6b/waveform/regression.log), [four replay tests](../../evidence/m8/6b/waveform/replay.log) and [28 Chrome checks](../../evidence/m8/6b/waveform/browser.log) passed. [Validation](../../VALIDATION.md) records the recovered tests and correction for masked simulation samples between reads. Physical-source tests used software fixtures only.

**M8.6B development source.** [28 release tests](../../evidence/m8/6b/release/pytest.log), [269 regressions](../../evidence/m8/6b/release/regression.log), [26 Chrome checks](../../evidence/m8/6b/release/browser.log) and [ten baseline comparisons](../../evidence/m8/6b/release/compatibility.log) passed. Both JavaScript syntax checks passed. [Methods and limits](../../VALIDATION.md). No physical validation.

**M8.6B development source.** [35 conversion tests](../../evidence/m8/6b/conversions/pytest.log), [234 regressions](../../evidence/m8/6b/conversions/regression.log), [twenty-three Chrome checks](../../evidence/m8/6b/conversions/browser.log), JavaScript syntax and [nine compatibility comparisons](../../evidence/m8/6b/conversions/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). No physical validation.

**M8.6B development source.** [22 timing tests](../../evidence/m8/6b/jitter/pytest.log), [212 regressions](../../evidence/m8/6b/jitter/regression.log), [twenty Chrome checks](../../evidence/m8/6b/jitter/browser.log), JavaScript syntax and [eight compatibility comparisons](../../evidence/m8/6b/jitter/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). No hardware or physical validation.

**M8.6B development source.** [21 hand movement tests](../../evidence/m8/6b/hand/pytest.log), [191 regressions](../../evidence/m8/6b/hand/regression.log), [sixteen Chrome checks](../../evidence/m8/6b/hand/browser.log), JavaScript syntax and [seven compatibility comparisons](../../evidence/m8/6b/hand/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). No physical qualification.

**M8.6B development source.** [26 rotation tests](../../evidence/m8/6b/orientation/pytest.log), [165 regressions](../../evidence/m8/6b/orientation/regression.log), [fourteen Chrome checks](../../evidence/m8/6b/orientation/browser.log), JavaScript syntax and [six compatibility comparisons](../../evidence/m8/6b/orientation/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). Synthetic observations only.

**M8.6B development source.** [23 lateral tests](../../evidence/m8/6b/lateral/pytest.log), [142 regressions](../../evidence/m8/6b/lateral/regression.log), [eleven Chrome checks](../../evidence/m8/6b/lateral/browser.log), JavaScript syntax and [five compatibility comparisons](../../evidence/m8/6b/lateral/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). No physical validation.

**M8.6B development source.** [23 clipping tests](../../evidence/m8/6b/clipping/pytest.log), [119 regressions](../../evidence/m8/6b/clipping/regression.log), [eight Chrome checks](../../evidence/m8/6b/clipping/browser.log), JavaScript syntax and [four compatibility comparisons](../../evidence/m8/6b/clipping/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). Synthetic results only.

**M8.6B development source.** [24 drift tests](../../evidence/m8/6b/drift/pytest.log), [95 regressions](../../evidence/m8/6b/drift/regression.log), [six Chrome checks](../../evidence/m8/6b/drift/browser.log), syntax and [three baseline comparisons](../../evidence/m8/6b/drift/compatibility.log) passed. [Methods and limits](../../VALIDATION.md). Synthetic results only.

**M8.6B development source.** [19 bank tests](../../evidence/m8/6b/bank/pytest.log), [78 regressions](../../evidence/m8/6b/bank/regression.log), JavaScript syntax and [three Chrome checks](../../evidence/m8/6b/bank/browser.log) passed. [Offline scope and regression correction](../../VALIDATION.md). No physical validation.

**M8.6B development source.** [24 observation checks](../../evidence/m8/6b/observation/pytest.log), [53 regressions](../../evidence/m8/6b/observation/regression.log) and [three baseline comparisons](../../evidence/m8/6b/observation/compatibility.log) passed. [Methods and limitations](../../VALIDATION.md). No physical or packaged validation.

**M8.6A development source.** [25 focused checks](../../evidence/m8/6a/planning/pytest.log), [209 regressions](../../evidence/m8/6a/planning/regression.log), JavaScript syntax and [11 Chrome checks](../../evidence/m8/6a/planning/browser.log) passed. [Offline acceptance and limitations](../../VALIDATION.md). The packaged build and hardware were outside this check.

**M8.4C development source.** [124 targeted tests](../../evidence/m8/4c/pytest.log) and [Windows Chrome](../../evidence/m8/4c/browser.log) passed, including method selection, rejection of unsuitable models and the refined ZIP. See [scope and limitations](../../VALIDATION.md). No hardware or standalone validation.

**M8.4B development source.** [117 targeted tests](../../evidence/m8/4b/pytest.log) and [Windows Chrome](../../evidence/m8/4b/final-browser.log) passed, including interrupted-prefix review, separate result decisions and source-preserving export. See [limits, corrections and earlier cue timeout](../../VALIDATION.md). No physical validation or standalone rebuild.

**M8.4A development source.** [103 tests](../../evidence/m8/4a/pytest.log) and [Windows Chrome](../../evidence/m8/4a/final-browser.log) passed, including preprocessing with defective observations and byte-identical CSV export. [Scope and earlier failures](../../VALIDATION.md). No physical validation.

**M8.3C development source.** [103 tests](../../evidence/m8/3c/pytest.log), [session and range controls](../../evidence/m8/3c/ruler.log), [approval](../../evidence/m8/3c/hub.log), [historical comparisons](../../evidence/m8/3c/legacy.log) and [raw recording](../../evidence/m8/3c/raw.log) passed. [Software evidence and limitations](../../VALIDATION.md). No physical validation.

**M8.3B development source.** [52 tests](../../evidence/m8/3b/pytest.log), [magnetic controls](../../evidence/m8/3b/final-browser.log), [geometry](../../evidence/m8/3b/geometry.log) and [twin regressions](../../evidence/m8/3b/twin.log) passed. [Methods and limitations](../../VALIDATION.md). No physical validation.

**M8.3A development source.** [48 passing tests](../../evidence/m8/3a/pytest.log) and [six Chrome views](../../evidence/m8/3a/views.log) cover centered, offset and side sensors on disposable software fixtures. [Commands and limitations](../../VALIDATION.md). Physical validation remains pending.

**M8.2C development source.** [126 tests](../../evidence/m8/2c/pytest.log), [guided Chrome](../../evidence/m8/2c/browser.log) and [legacy Chrome](../../evidence/m8/2c/legacy.log) passed. Synthetic EVID1 passed. RAW1 missed two timing checks once and passed in isolation. All rows matched in each run. [Commands and limits](../../VALIDATION.md). No physical recording or release rebuild.

**M8.2B development source.** [121 tests](../../evidence/m8/2b/pytest.log), [two paced runs](../../evidence/m8/2b/paced.log) and the [Chrome workflow](../../evidence/m8/2b/final-browser.log) passed with simulated motion and ports. [Commands, results and limits](../../VALIDATION.md). No physical timing claim.

**M8.2A development source.** [105 targeted tests](../../evidence/m8/2a/final-pytest.log) and the [served Windows workflow](../../evidence/m8/2a/final-browser.log) passed. Signed reference selection, uncertainty and review used synthetic counts. [Commands, corrections and limitations](../../VALIDATION.md).

**M8.1 checkpoint.** [21 performance checks](../../evidence/m8/1d/integration/performance.log), [one compiled sketch to archive test](../../evidence/m8/1d/integration/sketch.log), [123 regressions](../../evidence/m8/1d/integration/regression.log), [three Chrome runs](../../evidence/m8/1d/integration/browser.log), [source launcher](../../evidence/m8/1d/integration/launcher.log) and [firmware recheck](../../evidence/m8/1d/integration/firmware.log) passed. See [budgets and limits](../../VALIDATION.md). [Bench procedure](M8_1_BENCH.md) pending.

**M8.1D matching firmware.** [Full Arduino build](../../evidence/m8/1d/firmware/board-build.log), [ESP32 image](../../evidence/m8/1d/firmware/image-info.log), [offline verification](../../evidence/m8/1d/firmware/verification.log) and [23 mocked desktop checks](../../evidence/m8/1d/firmware/desktop.log) passed. [Commands and limits](../../VALIDATION.md). LCD compatibility, timing and physical operation remain unverified.

**M8.1D read-only diagnostics.** [19 tests](../../evidence/m8/1d/diagnostics/pytest.log) and [JavaScript syntax and headless Chrome checks](../../evidence/m8/1d/diagnostics/browser.log) passed. All device replies were simulated. See [validation](../../VALIDATION.md) for commands and limitations.

**M8.1D paced PC transport.** [15 tests passed](../../evidence/m8/1d/transport/pytest.log). [RAW1](../../evidence/m8/1d/transport/RAW1.json) and [EVID1](../../evidence/m8/1d/transport/EVID1.json) each sealed 3,600 matching rows. [Commands and limits](../../VALIDATION.md). No hardware measurements.

**M8.1D PC receiver isolation.** [Five stalls reproduced](../../evidence/m8/1d/receiver/before.log) before correction. [23 tests passed](../../evidence/m8/1d/receiver/pytest.log) with mocked ports and disposable SQLite journals. [Commands and limits](../../VALIDATION.md). No physical test.

**M8.1D serial isolation.** [Seven transmit checks and 16 regressions](../../evidence/m8/1d/tx/check.log) passed with desktop stubs. [ESP32 object compilation](../../evidence/m8/1d/tx/esp32-object.log) passed. [Commands and limitations](../../VALIDATION.md). No hardware timing or throughput measurement.

**M8.1D temperature isolation.** [Seven probe checks, four LCD checks and five protocol checks](../../evidence/m8/1d/probe/check.log) passed on the desktop. The [ESP32 sketch object](../../evidence/m8/1d/probe/esp32-object.log) compiled. See [validation](../../VALIDATION.md) for the commands. No linked firmware or hardware test for this change.

**M8.1D LCD scheduling.** [Four desktop sketch checks](../../evidence/m8/1d/lcd/check.log) passed with simulated display delays. [Validation](../../VALIDATION.md) records the command and limitations. No hardware test.

**M8.1D export timing only.** [Seven targeted checks passed](../../evidence/m8/1d/timing/pytest.log) with synthetic timestamps. [Validation](../../VALIDATION.md) gives the command. No hardware or stress test.

**M8.1C source checks · 13 December 2026.** [118 Python tests](../../evidence/m8/1c/regression.log), [four Chrome runs](../../evidence/m8/1c/served.log), [desktop sketch checks](../../evidence/m8/1c/native.log) and [ESP32 compilation](../../evidence/m8/1c/board-build.log) passed. [Validation](../../VALIDATION.md) records exact commands and caveats. No physical or independent accuracy evidence.

**M8.1B source checks · 13 December 2026.** [84 Python tests passed](../../evidence/m8/1b/regression.log), [three served Chrome runs passed](../../evidence/m8/1b/ui-final.log), [simulated sketch interoperability passed](../../evidence/m8/1b/interoperability.log) and [ESP32 compilation passed](../../evidence/m8/1b/board-build.log). [Commands and limitations](../../VALIDATION.md) include the LCD warning. No physical operation or independent measurement tests.

**M8.1A source checks · 13 December 2026.** [64 Python tests passed](../../evidence/m8/1a/regression.log) with one deprecation warning. [Node syntax and both served Chrome runs passed](../../evidence/m8/1a/ui-final.log) against software ports. See [commands and evidence limits](../../VALIDATION.md). No new firmware build, physical test or independent measurement validation.

These historical results came with Studio. See [validation](../../VALIDATION.md) for M0 through M7 on Windows and [the calibration procedure](M3_CALIBRATION.md) for the current independent bench gates. Historical stroke settings apply only to their original setups.

For the upstream checks and physical acceptance gates, see **`docs/RELEASE_7_1_VERIFICATION.md`**. That upstream test suite passed **28/28 Python tests**, eight UI render checks and a 14-screenshot Chromium walkthrough without JavaScript page errors. The local server started, responded at `/api/health`, and refused a second simultaneous instance. Original Studio 7 evidence follows for comparison.

---

# VibraSense Studio 7 — verified software acceptance record

**Build review date:** 11 December 2026 (source review on Linux; real hardware not connected).

## Passed

| Scope | Verification | Outcome |
|---|---|---|
| Python source | `python -m compileall -q app engines start.py` | PASS |
| Frontend syntax | `node --check web/app.js` | PASS |
| API / data / scientific smoke | `python -m pytest -q tests/test_instrument.py` | **8 passed** |
| UI template rendering | `node tests/render_smoke.cjs` | **8 pages rendered**, no JS exceptions |
| Real headless Chromium UI integration | `python tests/browser_offline.py` using in-process FastAPI bridge | **12 screenshots generated, zero page exceptions**; included one entire guided DEMO release, device connection, sensor/library/simulation/history/settings navigation |
| ESP32 source syntax | `g++ -std=c++17 -fsyntax-only -x c++ -I tests/firmware_mocks firmware/VibraSense7/VibraSense7.ino` | PASS (C++ host shims only, **not** a real Arduino board compile) |
| Data provenance | Preserved 44-source calibration archive, immutable Z-Stable v6 7 anchors, separate original source ZIPs; archive ZIP integrity | PASS |
| Historical model replay | Original v6 anchor at 100 mm maps within 0.5 mm of source Z anchor in its archived geometry | PASS software parity only; independent ruler accuracy unverified |
| Live historical archive comparison | Evaluates all available measured axial sessions at a known ruler Z and ranks their magnetic residual; active profile unchanged | PASS software test |
| Five-trial end-to-end | Explicit DEMO device captured 5 repeated releases, 5 raw CSV records and ZIP export, 100 Hz synthetic samples | PASS; **0 physical accepted** as intended |
| Scientific safety gate | Demo data never accepted as real known-fluid training; absent measured references cannot produce viscosity or qualified LCD results | PASS |
| Physics simulation | k=7, buoyancy, added mass and nonlinear drag; output units and positive energy trend checks on example | PASS numerical smoke; physical validity unverified |
| Calibration revisioning | Add a new candidate point without changing historical anchors, refuse activation before 2 independent ruler validations | PASS |

**UI sandbox detail:** Chromium in this isolated environment blocks navigation to `http://127.0.0.1` and `file://`. We instead loaded the actual HTML/CSS/JS into `about:blank` and proxied `fetch('/api/*')` to the actual FastAPI `TestClient`. This genuinely tests browser DOM interactions, JavaScript events, charts and API behavior, but is not identical to starting a production browser through Windows and does not test a real serial port. Screenshots under `docs/qa/` are visual evidence from that controlled UI run.

## Explicitly not tested or certified

- Target-board ESP32 firmware build/upload; current v6 anchor calibration backup/NVS migration.
- Actual USB COM-port connect, hostile port ownership, hardware timestamps, checksum transfer in physical Windows setup.
- QMC magnetometer real-range noise, overflows, magnetic drift, physical sensor-to-target position accuracy.
- DS18B20 temperature accuracy and LCD1602 electrical safety, real display pages, target CPU/memory timing.
- Physically measured k, moving mass/radius/vessel and repeatability across actual release amplitudes.
- Physically validated cP/cSt accuracy on water, glycerin and opaque oil. **No certified viscosity claims.**
- A native Windows `.exe` build. `Build Windows EXE.bat` exists, but must be run and tested on Windows.

## Future acceptance checklist

On your Windows PC with sensor and LCD wired safely, run:

1. `Start VibraSense.bat`, confirm page and select physical COM port. Verify handshake firmware `5.0`/`5.1` and raw live XYZ.
2. Check DS18B20 against thermometer and LCD startup/screen modes.
3. Complete ruler-validation sequence at three withheld positions with the current magnet geometry.
4. Test 100 Hz **fresh** raw sample acquisition and 20-second capture with no sequence or CRC gaps; check blocking of Serial Monitor conflicts.
5. Complete five good water trials at measured temperature/density with controlled 30–40 mm release; save raw CSV and per-release annotations.
6. Repeat known-fluid measurements spanning viscosity; verify independently against withheld fluid and propagate uncertainties.
7. Run full Windows packaging and UI walkthrough, including backups and restart persistence.

**No number in this report is an unsupported physical accuracy claim.**
