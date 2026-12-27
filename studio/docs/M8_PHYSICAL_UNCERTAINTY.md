# Physical uncertainty

Run **Start VibraSense Dev.bat** and open **Advanced → History**. Replay a trial, open preprocessing and expand **Compare methods and assumptions**. Find **Physical uncertainty** below [Signed force balance](M8_FORCE_BALANCE.md). Refine a provisional comparison to check competing models.

## Read a result

The [inverse identifiability review](M8_INVERSE_IDENTIFIABILITY.md) uses these ranges to check whether different loss contributions can explain the same damping.

- The first number uses the recorded inputs. The joint range varies every listed input across its endpoints. Expand a result to see what changes when just one input varies. A wide row identifies an input worth checking. The rows can interact, so do not add their widths.
- **Conditional** means the result depends on the stated model and the available evidence. **Conflict** keeps the separate decay results visible when supported models disagree. **Withheld** gives the reason a comparison is unavailable. One missing fluid or force comparison does not erase an otherwise supported spring calculation.
- These are sensitivity checks. They establish neither statistical coverage nor instrument accuracy. The method assigns no distribution to the input ranges. Values from the same release can be correlated. Independent variation of the remaining input ranges gives an outer envelope and may include combinations the apparatus cannot realize.
- Use the probe readings, density reference, loading and unloading measurements and signed ruler to investigate large effects. Check the shared spring calibration span before interpreting any extrapolation.

## Evidence and calculations

The mechanical comparison requires a complete accepted physical buffered release with verified files, a matching setup, measured equilibrium, an approved rechecked ruler, clear immersed travel, positive modeled tension, independent density at the recorded state and spring calibration. It excludes repairs, spikes, gaps, unsupported rows and unresolved travel. A labeled final rest candidate can contribute to observed travel. It cannot replace equilibrium or enter a force window.

For each result, the calculation evaluates the nominal point, the two endpoints of each input in turn and the simultaneous endpoint combinations. The admitted functions are monotone in each input with the others fixed, or linear with an endpoint extremum. The same physical input gets one slot wherever it occurs in a formula.

### Travel and spring

- Upper and lower positions are the minimum and maximum positive-down ruler readings after release. Each has the ruler allowance ±u. The common measured zero cancels from their difference. The travel allowance is ±2u. For minimum spring demand, upper position and measured zero each retain their own ±u.
- With moving mass M in kg, diameter D in m, density ρ in kg/m³ and stiffness k in N/m, the sphere displaces mass B = ρπD³/6. The static load F = (M − B)g uses g = 9.80665 m/s². The zero-preload static extension is F/k. Minimum spring demand is F + kx, where x is upper position minus equilibrium in metres. This keeps one k across static and moving terms. The output uses mm and N and checks agreement with the [spring review](M8_SPRING_TENSION.md).

### Temperature and flow

The before and after readings share one thermometer offset from the measured setup. The mean retains the full probe allowance. Combine the smaller reading minus the allowance and the larger reading plus the allowance to screen reference applicability. Drift above 0.5 °C, missing thermometer uncertainty or an envelope outside the reference ±0.5 °C withholds the fluid budget. The pair cannot bound unobserved fluctuations between readings.

Use the [existing fluid calculation](M8_FLUID_CONSISTENCY.md) for ν = μ/ρ and Re = ρUD/μ in SI, displayed as cSt and a dimensionless number. Speed U carries the ruler and derivative-filter sensitivity. The dynamic input uses its supplied reference uncertainty or the current sample estimate's indicative error. Unknown flow behavior makes constant viscosity an assumption.

For a [rate-dependent reference](M8_VISCOSITY_INTERPRETATION.md), evaluate the documented normalized law at each speed and diameter combination, then convert the apparent value with density. Keep the index, time scale and reference rate fixed because their uncertainties are unavailable. No constant-viscosity Reynolds value follows. A single state provides no temperature law for density or viscosity. No correction to either value is inferred.

### Decay models

One supported [force interval](M8_FORCE_BALANCE.md) must match the energy, timing and [isolated inertia](M8_BUOYANCY.md) evidence. For equivalent linear loss c in N·s/m, β = c/(2m) in 1/s. The positive energy and timing ranges were each formed with k at the corresponding endpoint. Divide each endpoint by its own k to recover c/k and timing m/k. These already include motion sensitivity. Do not add ruler uncertainty again.

- Timing gives β = (c/k)/(2m/k). The shared k cancels exactly.
- The isolated sphere gives β = k(c/k)/(2(M + CₐB)) with Cₐ = 0.5. A separate model scenario varies Cₐ from 0 to 1 along with the other inputs. This sweep has no assigned probability.

The models remain separate even if their ranges overlap. The comparison cannot quantify wet attachments, wall and end effects or model discrepancy. Total loss does not isolate fluid drag. No viscosity is inferred from these decay rates.

## Export

The review ZIP includes `manifest.json → physical_uncertainty`. It records version, status, reason, applicable setup and ruler revision, half-open row ranges, nominal inputs, joint ranges and `by_input` ranges in the output's units. The source includes the measured setup's `temperature_u_C`. Both quick and refined review identifiers cover the corresponding uncertainty result. The original CSV, trial acceptance, recovery and model selection remain unchanged.
