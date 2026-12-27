# Fluid history force

Run **Start VibraSense Dev.bat**. In **Advanced → History**, replay a saved trial, open preprocessing and expand **Compare methods and assumptions**. Find **Fluid history force** below **History-dependent damping**. Refine to check the exponential fit. A refusal in the sphere calculation can coexist with a supported exponential response.

## Reading the comparison

The [signed force balance](M8_FORCE_BALANCE.md) uses two-cycle projections with total damping. Adding these half-swing history estimates to that sum would count losses twice.

Each value is a signed mean over the first complete turn-to-turn interval of a supported stretch. Positive force points down. The display uses mN and the ZIP uses N. History effects can return energy to the moving assembly. The sign need not oppose its current velocity.

- **Exponential velocity memory** converts a supported displacement fit into a model force. Other mechanisms can produce a similar response. Its relaxation time does not define a fluid property.
- **Sphere acceleration history** uses a separately registered viscosity standard, measured sphere dimensions, density and the recorded trajectory. This isolated-sphere calculation assumes a Newtonian fluid, unit history scale and rest before the recorded hold. A steady hold cannot prove that the surrounding fluid was at rest.
- **Ambiguous** means sensitivity includes zero and the direction is unresolved. **Withheld** explains which support is missing. **Conflict** keeps competing evidence separate. The review never adds these models to one another, subtracts a force from the measurement or qualifies viscosity.

## Evidence and timing

The [calculation](../app/history_force.py) uses the [existing memory comparison](../app/history_damping.py) to locate a steady hold, release and supported original rows. It checks setup, signed ruler, measured equilibrium, branch of motion, clock, travel and immersion. A missing hold, interrupted path, reconstructed sample, unresolved turn or changed ruler blocks the comparison. An air control cannot establish liquid history. The first turn starts the averaging window. Earlier samples back to the start of the hold supply motion history, including the release cue.

## Exponential model

The accepted fit uses `h′ = v − h/τ`. Its implied effective mass is `m = k/ω₀²`. The model force is `−m g h`, where g is the fitted coupling in s⁻² and h is in metres. The review checks the saved residuals against the signed trajectory and repeats the initial-state consistency check without refitting.

For a secant from time tᵢ to tᵢ₊₁ with spacing Δt, its displacement increment contributes to the state at time B with weight `exp(−(B−tᵢ₊₁)/τ) τ (1−exp(−Δt/τ))/Δt`. Integrate the state equation to get the mean over [A,B] from `τ (x(B)−x(A)−h(B)+h(A))/(B−A)`. The nominal result starts from the fitted state at A.

The sensitivity calculation bounds each increment weight at both ends of the fitted time range. It propagates ruler error, the earlier fit's assumption of at most twice the excursion in initial memory, and changes on an alternate grid retaining both ends. The carry limit uses the slowest decay. The display reports remaining state in mm. Stiffness and fitted rate sensitivities bound inertia. Products of inertia, coupling and mean state give conservative force ranges.

## Isolated sphere reference

The [twin](../app/twin.py) uses the [MathLab kernel](../engines/mathlab/forward.py) with acceleration weighted by `1/√(πt)`. For unit history scale the coefficient is `H = 6π a² √(ρ μ)` in kg/√s, with radius a in m, density ρ in kg/m³ and dynamic viscosity μ in Pa·s. The review propagates the radius, density and viscosity endpoints. It requires agreement with the [sphere drag evidence](M8_SPHERE_DRAG.md) for the same trial, temperature, release and setup. An empirical estimate from this sample cannot serve as an independent viscosity. The entire reviewed Reynolds range must be below 0.1 to evaluate the force reference. This screen alone cannot establish low Reynolds number at every instant. No wall or end correction is inferred.

Use piecewise linear displacement on the original ticks. Each change Δvᵢ in secant velocity at time tᵢ contributes the following signed mean force over [A,B] for tᵢ < B.

`−2 H Δvᵢ [√(B−tᵢ) − √max(A−tᵢ,0)] / [√π (B−A)]`

This integrates the kernel before summing velocity changes and avoids a singular force sample at a velocity jump. Ruler sensitivity uses the absolute sum of the combined position weights. A second calculation using alternate rows retains the hold start and both turn endpoints. The range includes this grid change. The initial velocity gain in N·s/m shows sensitivity to changing the assumed velocity just before the hold. It cannot bound arbitrary earlier acceleration or preexisting fluid motion. All displayed intervals describe input and sampling sensitivity without a statistical coverage guarantee.

## ZIP evidence

In `manifest.json → history_force`, use `linear_run` to match the original fit and `[start, stop)` for the rows of the mean, including the second turn at `stop−1`. The exponential and sphere records have separate reasons and sensitivity evidence. The full fitted residuals remain under `history_damping`. The actual `fluid_force_N` stays null. No instantaneous force series is added to `processed.csv`. The original `raw.csv` and the selection, recovery and acceptance decisions remain unchanged.
