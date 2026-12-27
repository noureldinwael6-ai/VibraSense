# Evidence inventory and migration record

The build is **new source** rather than a destructive patch to the old Kilo project. The full historical Kilo/Codex app ZIP, the unmodified V6 complete package, and the original calibration/research ZIP are included in `archives/`. These are recovery resources; no prior files were rewritten.

| Evidence | Where preserved | Operational role | Trust level |
|---|---|---|---|
| 7 Z-Stable v6 measured anchors | `calibrations/VibraSense_v6_WORKING_ANCHORS_7.csv` | Historical Z profile; ruler verification required on present geometry | Measured historical |
| v4.2 40 and v7 111 XYZ records | `calibrations/library.zip` | Compare/model as separate geometries; not pooled | Measured historical |
| 44-source calibration index | `calibrations/library.json`, `library.zip` | Search, inspect original rows, rank geometry, import candidate profiles | Mixed: measured, indexed, planned, simulated |
| COM3 3 newer anchors | `calibrations/COM3_v3_2026-12-08_measured.csv` | Separate potential current geometry, needs verification | Measured historical |
| FINAL 4.0 damping | `engines/v4/`, original ZIP in archives | Robust magnetic features/period and model quality flags | Algorithm tested; physical inference conditional |
| V5 ESP32 capture source | Archived in `VibraSense6_Original_Unmodified.zip` | Preserved VS5 protocol and 100Hz target | Hardware-not-commissioned here |
| VS5.1-guided LCD extension | `firmware/VibraSense7/VibraSense7.ino` | Clear READY/MODE/ZERO/HOLD/RELEASE/REVIEW/RESULT pages | Host syntax tested only |
| Measured water waveforms | `reference_data/` and V6 archive | Replays/signal reference; not real viscosity training | Measured water, uncertain release dimensions |
| V6 190,944 simulations/scenario library | Original V6 unmodified ZIP, adapted solver in `engines/v6/` | Physically constrained candidate inference, virtual visualization | Simulated, not independent fluid calibration |
| V5 CFD screenshots | `assets/cfd/` | Contextual gallery | Historical post-processing images only |
| Actual new user samples | Saved OUTSIDE app in `%LOCALAPPDATA%\VibraSenseStudio7` | Real source for future empirical calibration only | Pending physical trials |

A verified ruler position and complete magnet geometry are necessary to decide which historical magnetic source can be reused. The archive ranker uses all independent measured source sets in comparison, without pretending that 158 points from changed configurations are one physical curve.
