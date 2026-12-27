# VibraSense Studio

VibraSense is a local laboratory application for studying fluid viscosity through damped motion. An ESP32 records magnetic field and temperature data. Studio processes the signals, compares measurements with reference fluids, and keeps a record of each trial.

**[Download VibraSense for Windows x64 (1.51 GB)](https://github.com/noureldinwael6-ai/VibraSense/releases/download/studio-match-2026.12/VibraSense-Studio-Windows-x64.zip)** · [Release notes and SHA-256](https://github.com/noureldinwael6-ai/VibraSense/releases/tag/studio-match-2026.12)

The portable download includes the application, calibration references, simulation banks, local Qwen assistant, ESP32 firmware and guides. GitHub’s **Code → Download ZIP** contains the [source project](#run-from-source).

[Operating guide](docs/Windows.md) · [Measurement model](PHYSICS_MODEL.md) · [Instrument setup](docs/Commissioning.md)

## Using Studio on Windows

1. Download the Windows x64 ZIP above and extract the whole archive into a new folder.
2. Open **Codex last version** and run **Start VibraSense.bat**. Keep the console open while using Studio.
3. Choose **Simulation** to explore the software without an instrument. For a physical test, check the [setup guide](docs/Commissioning.md) before connecting the ESP32.
4. For a measurement, select **Calibration** for a known fluid or **Test fluid** for a sample. Confirm the instrument, sample density, sensor temperature and release count. Set equilibrium, save the initial stretch, then follow the release prompt.
5. Review the recorded trials in **Analysis & library**. Export an experiment ZIP for a single sample or make a full backup before moving computers.

Studio stores local data under `%LOCALAPPDATA%\VibraSenseCodex` by default. A source checkout or release download does not transfer your experiment history.

## How to read a result

- **Real references** include water, sunflower cooking oil and CPC Superex 1000 SAE 50 motor oil. A nearby reference describes a calibration point at its own temperature and density. Similar motion cannot establish a sample's identity.
- **Model comparisons** show the spread between methods. Closeness to a reference alone cannot establish accuracy. Check temperature, density, apparatus, repeatability and quality flags before interpreting a result.
- **Simulation and local AI** support interpretation. Keep experimental data separate from simulated results. Physical accuracy requires independent validation.

## Source layout

| Area | Purpose |
| --- | --- |
| [Application](studio/app) and [interface](studio/web) | Acquisition, workflow, storage, numerical fitting, local assistant and reports |
| [Firmware](studio/firmware/VibraSense7) | ESP32 sketch, sensor buffering, probe and serial transport |
| [Calibration library](studio/calibrations) and [reference assets](studio/reference_data) | Built-in calibration tables, example traces and model parameters |
| [Engines](studio/engines) and [simulation banks](Windows/research) | Numerical solvers and checksum-verified MathLab and digital twin data |
| [Engineering notes](studio/docs) | Methods, geometry, limitations and experimental procedures |
| [Tests](studio/tests) and [tools](tools) | Regression cases, diagnostics, backup recovery and packaging |

## Run from source

Use Windows x64, Python 3.12 and PowerShell from the repository root. The example uses a separate profile outside the checkout.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r studio\requirements-dev.txt
.\.venv\Scripts\python.exe run_studio.py --offline --data-dir "$env:LOCALAPPDATA\VibraSenseSandbox"
```

The offline flag disables Ollama. The separate portable Windows kit bundles the Qwen runtime. For packaging, the [Windows build script](tools/m7/build.ps1) builds the application with pinned dependencies and the compact research banks. Firmware images and the offline model runtime are separate release components.

### Focused checks

```powershell
$env:PYTHONPATH = "$PWD\studio;$PWD"
$env:VIBRASENSE_DATA_DIR = Join-Path $env:TEMP ("VibraSenseTests-" + [guid]::NewGuid())
$env:VIBRASENSE_CODEX_DATA_DIR = $env:VIBRASENSE_DATA_DIR
$env:VIBRASENSE_OFFLINE = "1"
.\.venv\Scripts\python.exe -B -m pytest -q studio/tests/test_axial.py studio/tests/test_four.py studio/tests/test_m5_scientist.py::test_reference_index_and_parameterized_search
```

Some historical tests and research tools require original private archives, equipment or development fixtures. The public snapshot includes the current software, built-in scientific assets and technical guides. Personal profiles, device backups, private recordings, development history and superseded distributions stay outside this repository. Personal attribution and image filenames were removed from the embedded search index and its integrity hash was renewed.

Third-party components retain their own notices. See the firmware notices and the license files bundled with the Windows distribution.

