# Magnetic field in the digital twin · M8.3B

See [reusing a mechanical trajectory](M8_TWIN_OBSERVATION.md) for bottom-mounted XYZ, units, cached motion and the offline projection function.

Open **Start VibraSense Dev.bat → Simulation studio → Scientific digital twin**. Select a setup or use [illustrative geometry](M8_GEOMETRY.md). Expand **Magnetic field and sensor limits**. These inputs describe a simulation. They never alter a measured rig, sensor settings, calibration approval or recording.

## Run a comparison

1. Start with a blank **Moment** to inspect the nonlinear XYZ shape. The normalized signal is zero at rest. Its vector length at the positive release is one before synthetic faults, provided that the two states have distinct fields.
2. To predict µT, enter the effective magnetic moment in A·m² for the assembled magnet and ball. Enter a symmetric per-axis limit if known. A blank limit leaves the range unchecked. Enter the background in world XYZ and the bias in sensor XYZ. Constant terms cancel in normalized differences but still consume sensor range.
3. Set magnet tilt and azimuth and any sensor roll and pitch relative to the saved mount. Enter a bound in degrees on each orientation error, plus an optional bound on the magnitude of the additional XYZ error in µT. A zero bound describes an idealized case. It does not assert perfect real alignment or zero noise.
4. Set the spacing you want to distinguish on the known vertical path. Run the simulation and choose **Plot field vs travel**. The cursor follows the ball. Inspect all three axes, the release projection and any turning points. Choose **Predicted magnetic XYZ (µT)** for the time history when a moment is supplied. Dashed limits show why the nominal field exceeds the selected range.
5. Change one assumption, rerun and compare. Save **Config JSON** for the exact scenario and its diagnostics. The trajectory CSV retains normalized XYZ and `sensor_valid`. With an entered moment it also contains `Bx_model_uT`, `By_model_uT` and `Bz_model_uT`. These are nominal predictions before range limits and synthetic faults. Rows outside the nominal range, missing rows and normalized rows without a usable reference have validity zero. Inspect validity before using any normalized values.

## Coordinates and scale

The vertical displacement `x` is positive down from equilibrium. World +Z is up. World +X points radially from the travel axis toward the sensor. For a centered mount choose the reference horizontal axis consistently. +Y completes the right-handed frame. With radial offset `d` and signed axial separation `h` at equilibrium, the magnet-to-sensor vector in metres is `r = (d, 0, x − h)`.

The moment direction is `(sin(t) cos(a), sin(t) sin(a), p cos(t))` for tilt `t` away from the reference pole, azimuth `a` from world +X toward +Y and pole sign `p` of +1 for up or −1 for down. The world-to-sensor rotation is `Rx(−roll) Ry(−pitch) Rz(angle) diag(1,s,s)`, where `s` is the reference sensor +Z sign. The radial angle is from the M8.3A setup. The two sign flips preserve handedness.

The ideal sensor vector in µT is

`R [0.1 (3 n (m · n) − m) / |r|³ + background] + bias`, where `n = r / |r|`.

The factor 0.1 combines the specified SI point-dipole factor of approximately 10⁻⁷ with 10⁶ µT/T. In relative mode a unit scale cancels in the normalization. No absolute field is inferred. The steel ball may distort the field. A finite source, close approach, magnetization changes or an unknown response curve can invalidate the approximation. The model does not convert raw counts to µT or apply a fitted ball correction.

## Why a position may be unsupported

The screen covers the continuous interval from −A to +A. Its 201 plotting samples do not determine acceptance. For each sensor component and the unit rest-to-release direction, the field projection has the form `k N(u) / (d² + u²)^(5/2) + constant` in scaled axial coordinates. The solver checks real derivative roots and endpoints for field extrema, then second-derivative roots and endpoints for slope extrema. Slopes are reported per millimetre. A turning Z component can coexist with a usable X or Y component.

A fixed projection must stay strictly monotone and have a minimum absolute slope times the requested spacing greater than twice the error bound. For orientation bound δ, the calculation uses `2 sin(δ/2)` times the maximum dipole amplitude for source rotation and again for sensor rotation, including the rotated background. It adds the specified vector error. The worst-case dipole amplitude uses the closest distance over the stroke. This is a conservative sufficient check for fixed geometry. Geometry uncertainty, time-varying background, material effects and normalized trace faults are outside this bound.

A range violation, possible overrange under the error bound, indistinguishable reference, or insufficient separation withholds support. Failure can reflect ambiguity or insufficient evidence to exclude it. The virtual-bank comparison additionally requires support along the release projection itself. Motion and nominal fields remain available for inspection. A successful check is conditional on the scenario and one prescribed axis. It cannot establish unique 3D reconstruction, physical displacement, velocity or viscosity. Independent ruler validation remains necessary.
