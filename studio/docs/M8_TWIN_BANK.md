# Which virtual waveforms can the twin reuse?

In **Start VibraSense.bat → Simulation studio → Scientific digital twin**, run at least eight seconds with bank access enabled. Choose **Bank compatibility loss**. The plot compares the simulated release with synthetic mechanical alternatives under the selected sensor pose. A small loss cannot establish the real viscosity or calibrate an apparatus. An overlaid recording stays separate. Use [Closest simulated responses](M8_TWIN_SEARCH.md) for the direct recording comparison.

**Config JSON** includes `bank_support`. Check the status, source member and profile digests, contributing profile IDs, excluded IDs and reasons, interpolation weights and the closest profile ID at each viscosity. The closest profile may change across the curve. A withheld comparison has a reason and no accepted `bank_sha256`. The expected member identity remains visible for diagnosis. Forward simulation remains available without the archive.

**Compare candidate strokes** uses the same field model and checks both directions of travel. The planner ranks supported strokes over the same set of mechanical profiles, using the two surrounding viscosity columns. It shows the number of profiles and lists screened-out strokes with reasons. When travel is known but no ranking is supported, **Travel limits only** lists the strokes that fit the selected travel. It supplies no recommendation or information score. Verify the apparatus and both holds independently.

## Why the source matters

The selected MathLab archive has three different kinds of data. The [reader](../app/twin_bank.py) pins the exact `data/wave_bank.npz` member and its ordered [18-profile metadata](../engines/mathlab/selected_profiles.csv). The original generator stores the signed mechanical path as `displacement = x/A` with `x(0) = +A` and zero initial velocity. The twin assigns that positive release to the downward hold of its symmetric unforced model. This is a simulation convention. No physical sensor pose is inferred from the archive.

| Archived quantity | Twin use |
|---|---|
| Signed `displacement` and axes | Interpolate the dimensionless motion across density and stroke, multiply by the requested stroke in mm, then [compute XYZ](M8_TWIN_OBSERVATION.md) for the current pose. |
| `magnetic` | Excluded. The earlier scalar polynomial lacks a verified sensor position and XYZ transform. It cannot be converted to displacement on that basis. |
| `re` or other features | Excluded as motion inputs. A derived number does not define a signed trajectory. |

The separate `current/inverse_ensemble.npz` waves have no approved signed-path mapping here. The twin does not substitute them when the MathLab bank is missing. The original calibration and inverse readers keep their own workflows.

## Compatibility rules

- The grid contains 18 synthetic mechanisms, six densities spanning 700–1600 kg/m³, seven strokes spanning 3–45 mm, 81 viscosities spanning 0.35–15000 cP and 161 times from 0 to 8 s at 20 Hz. The reader checks the axes and profile order and never extrapolates. Only finite-Re drag is supported. The bank has no independent temperature dimension. Temperature influences the comparison through the supplied fluid properties.
- Each illustrative profile retains its own mechanics. The twin imposes the current immersion, fill, clearance, magnet and sensor pose. It checks confinement, buoyancy, restoring stiffness, rod length and travel for the archived sphere and vessel. A saved setup also requires verified placement and matching mass, stiffness, sphere, vessel and rod dimensions. The code allows only numerical roundoff for that match. Legacy or different apparatus cannot claim a match.
- The normalized XYZ projection uses the clean rest-to-release chord. The continuous field screen must support that chord. Invalid target samples and intervals touching missing data are excluded at bank timestamps. The 0.04 normalized tolerance remains a conditional diagnostic.
- The reader verifies the member SHA-256 before loading motion, axes and IDs. It keeps one read-only bank in memory and checks file identity, size and timestamps for reuse. It rechecks digests on reload. No archived program is executed and no simulation bank is generated or rewritten.
