# Bottom-mounted apparatus · M8.3A

For measured displacement, continue with [session-specific ruler calibration](M8_RULER.md).

Use **Start VibraSense Dev.bat → Calibration hub → Measure an apparatus**. New setups default to **Below the beaker**. Enter the actual measurements. The example dimensions in the digital twin are for simulation only. If a dimension or orientation is unknown, keep the observation as raw evidence until you can measure the setup.

## Record the geometry

- Use the sphere centre at rest as the origin. The vertical axis points down. The upper hold is −A, equilibrium is 0, and the lower hold is +A. Enter a positive magnitude for a signed hold in the recording guide. The selected sign identifies the direction.
- Measure inside diameter, fill depth from the liquid surface to the inside base, and immersion from the surface to the sphere centre at rest. Measure the free mechanical travel each way and enter the smaller value. Include the length uncertainty. The drawing ends at the liquid surface and does not infer the height of empty glass above it.
- Measure the magnet centre relative to the sphere centre. Positive is below. Enter zero only if the centres coincide. Record the reference magnet north pole direction and sensor +Z direction. The saved mount uses up or down. The [vector simulation](M8_VECTOR_FIELD.md) can vary tilt and orientation separately without changing this record.
- For bottom mounting, measure the bottom thickness and the vertical distance from the outside base to the active sensing element. Radial offset measures the horizontal separation from the oscillation axis. Zero means centered. For an offset, measure its direction in the sensor XY plane from +X toward +Y. Use 0° by convention when centered.
- Use **Beside the beaker** only for a side mount. The sensor height is positive above the sphere's equilibrium position. The radial distance must clear the vessel radius and the uncertainty margin. Check actual wall and housing clearance separately.

## Check the result

Choose the saved setup in the **Scientific digital twin**. The measured controls are locked. Switch between **2D section** and **3D orbit**. The green dot is the sensing element. The dashed line joins it to the magnet centre. The displayed distance follows the motion. The diagnostics give the distance at rest and minimum modeled clearance for the selected stroke. The section passes through the radial offset. Rotation in the sensor XY plane changes the field components, not this section.

For a bottom mount the axial separation at rest is

`fill depth − immersion + bottom thickness + depth below outer base − magnet offset`.

At signed displacement `x`, distance is `hypot(radial offset, axial separation − x)`. The twin uses metres in the solver and millimetres in the form, ruler and trajectory. The normalized signal is relative. [M8.3B](M8_VECTOR_FIELD.md) also supports nominal XYZ in µT with an entered moment. Physical displacement still requires calibration.

Travel must stay strictly inside the mechanical, surface and base limits of both the sphere and the magnet. The calculation deducts twice the recorded length uncertainty and checks radial clearance for the sphere, rod and magnet. The planner uses the smaller signed travel limit. A planned or marked magnitude at or beyond that limit pauses the PC release cue. Preserve the attempt and review the setup. A software check cannot guarantee physical clearance.

## Keep the ruler origin with the data

Use **Calibration hub → Measure and verify ruler positions**. Enter signed displacement from equilibrium for live points and imported `z_mm`. Reserve independent validation points. Changing placement creates a different setup identity. Keep the old setup, references and trials intact.

Earlier M3 setups retain their original 0–300 mm ruler convention and unverified sensor placement. Their replay uses illustrative side geometry. The separate legacy profile controls in **Sensors & distance** still use each profile's historical origin. Do not reinterpret those positions as signed travel. Re-measure a setup before using the new coordinate system. Old M4.1 scenario files load as side simulations. M8.3A scenarios retain their explicit mount in the configuration JSON.
