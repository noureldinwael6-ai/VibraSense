# Newtonian and apparent viscosity

## Register an independent source

Run **Start VibraSense Dev.bat**. For a known standard, record its independently supplied viscosity in cP, reference source, density and density uncertainty. Use a measured sphere setup and an approved signed ruler for a motion comparison.

Open **Calibration hub → Dry baseline and known-fluid campaigns**. Choose the known-fluid experiment and enter the batch, reference temperature and viscosity uncertainty. Under **Flow behavior for this batch**, choose the evidence that applies to this sample.

| Choice | Evidence to enter | What the review can report |
|---|---|---|
| Unknown or undocumented | Leave the default for a single value without a flow curve or statement of behavior. | The original reference or sample estimate with behavior unknown. |
| Newtonian | Identify an independent certificate or flow curve documenting effectively constant viscosity and its valid rate interval in 1/s. | The supplied reference viscosity within that interval. |
| Rate-dependent | Identify the independent curve, its rate interval, the rate of the entered cP value, index n and time scale τ in seconds. | A model-dependent apparent value at the characteristic rate. |

Archive the campaign. The declaration is optional and becomes part of the immutable [campaign record](../app/m3/models.py). The operator is responsible for the accuracy and applicability of the external source. The application verifies the stored record, matching conditions and supplied numbers. It cannot authenticate the certificate. Rate-dependent campaigns are diagnostic only and are excluded from the hub's constant-viscosity calibration groups. Existing records retain their original hashes. A previously undeclared campaign remains unclassified.

## Inspect a saved trial

In **Advanced → History**, replay the trial, open preprocessing and expand **Compare methods and assumptions**. The interpretation appears beside **Sphere Reynolds number**. Quick and refined reviews use the same documented conditions.

A damping estimate, an empirical sample value, the fluid name and a fitted nonlinear oscillator cannot independently identify flow behavior. For unclassified inputs the earlier [Reynolds diagnostic](M8_FLUID_CONSISTENCY.md) retains its explicit constant-viscosity assumption. A declared rate-dependent reference or a failed applicability check blocks the constant-viscosity Reynolds calculation and downstream steady drag and sphere history estimates. No result here qualifies a measurement or changes trial acceptance.

## Calculation and limits

The [interpretation](../app/rheology.py) uses the recorded temperature pair. Both readings must lie within 0.5 °C of the reference and each other. There is no temperature correction. The campaign and accepted release must match the reference, calibration setup, raw digest, signed ruler and density evidence.

The characteristic rate proxy is `γ = U/a` in 1/s. U is the existing 99th percentile of absolute filtered post-release ruler speed in m/s. The radius a is half the measured diameter in metres. The lower rate uses the lowest speed and largest radius. The upper rate uses the highest speed and smallest radius. The entire sensitivity interval must lie within the source's rate domain. The rate is a motion scale. It does not measure local shear at the sphere, wall or attachments.

For a documented Newtonian interval, the source value and its uncertainty apply unchanged. For a rate-dependent model, the [MathLab forward equation](../engines/mathlab/forward.py) supplies the rate dependence. Normalize it at the reference rate γᵣ of the entered viscosity μᵣ.

`μ_app(γ) = μᵣ [(1 + (τγ)²) / (1 + (τγᵣ)²)]^((n−1)/2)`

A zero reference rate is appropriate only for a documented zero-rate limit. With positive τ, values of n between zero and one model thinning. Values above one model thickening. Do not use this equation for a different constitutive law. The review never fits n or τ from this release. A single characteristic value cannot describe all rates through the cycle or establish a material law.

At fixed n and τ the response is monotone. The review combines the two rate endpoints with the viscosity uncertainty endpoints and converts using the same independent density and its uncertainty. The result includes cP, Pa·s, cSt and m²/s. The kinematic equivalent inherits the model dependence of the dynamic value. Sensitivity excludes uncertainty in n and τ, temperature variation beyond the matching check and model discrepancy.

## Evidence

In the reviewed ZIP, `manifest.json → fluid_consistency → fluid` retains the input reference values, temperature, campaign and record identifiers. A supplied law is under `fluid.rheology`. The `motion` and `interpretation` entries hold the trial interval, rate proxy, decision, units and sensitivity or refusal. The original recording and processed rows stay unchanged. Changing the supporting evidence invalidates a stale review.
