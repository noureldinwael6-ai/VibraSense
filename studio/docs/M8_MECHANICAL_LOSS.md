# Mechanical friction and dry loss

Run **Start VibraSense Dev.bat**. In **Advanced → History**, replay a saved trial, open preprocessing and expand **Compare methods and assumptions**. Find **Mechanical friction and dry loss** below **Energy dissipation**. Refine the review to check for competing models before interpreting a result.

## What the ranges mean

The [fluid history comparison](M8_HISTORY_FORCE.md) checks how earlier motion affects the predicted force. Keep those estimates separate from the loss ranges below.

- **Sliding friction** is the magnitude of a constant force opposing the direction of motion. The display uses mN. A positive lower bound means the ideal sliding model needs this term to explain the turn heights. Other physical effects can produce similar changes.
- **Total linear loss** is the coefficient multiplying speed in N·s/m. Both linear mechanical loss and linear fluid resistance contribute. Any two nonnegative contributions with the same sum predict the same trajectory in this model. A single release cannot identify either contribution separately.
- **Air controls** still include air resistance. Compare repeat releases under the same setup and ruler revision. No air result, assumed dry loss or simulator setting is automatically subtracted from a liquid result.
- **Work** shows the friction and total linear contributions in µJ alongside the change in spring energy inferred at the turns. Range endpoints may come from different parameter choices. Adding their maxima does not give a predicted loss.

**Ambiguous** means zero friction has not been ruled out. **Conditional** means the screened ranges exclude zero friction under the stated assumptions. **Withheld** means the required evidence or supported motion is missing. **Conflict** flags incompatible evidence. Inspect the local results separately. No status establishes physical contact, certifies a dry baseline or qualifies viscosity.

## Which observations qualify

The [comparison](../app/mechanical_loss.py) uses accepted buffered trials with original verified rows, measured equilibrium, rechecked signed ruler and matching setup, mass, stiffness and release evidence. It reuses the [oscillator](../app/linear_damping.py) and [energy](../app/energy_loss.py) intervals. It screens for a friction contribution within those existing supported intervals. A release with severe sticking or a failed energy check can yield no result.

Each interval needs 6–128 alternating turns on a continuous clock. The upper limit bounds the pairwise calculation. Ruler and equilibrium uncertainty and adjacent sample variation come from the energy turn records. The half-period sensitivity must overlap all measured half-swings allowing one sample at either turn. The model requires continued sliding from each starting turn, a physically compatible inertia range and overlap between work and energy ranges. Refined evidence for competing drag, memory or [cubic restoring force](M8_RESTORING_FORCE.md) blocks attribution. Results from distinct intervals are never averaged.

## Calculation

Assume a linear spring of stiffness k, constant effective mass m, no external work and sliding reversals without a sticking phase. The force law is `−kx − c v − F sign(v)`. Here F ≥ 0 and c ≥ 0. The [twin](../app/twin.py) smooths its friction term below 0.0002 m/s. This turn comparison uses the ideal sliding limit and cannot characterize the low-speed transition.

For a half-swing of duration T, take `r = exp(−cT/(2m))` and `f = F/k` in metres. The opposing force shifts the spring centre by f during that half-swing. For successive positive turn heights A about measured equilibrium, `Aᵢ₊₁ = r Aᵢ − (1+r)f`. Writing `R = (1−r)/(1+r)` gives

`Aᵢ − Aᵢ₊₁ = R (Aᵢ + Aᵢ₊₁) + 2f`.

Sum this relation over each half-swing, each prefix and each suffix. For a block of n half-swings, twice n times f equals the first height times (1−R), less the last times (1+R), less twice R times the sum of interior heights. Vary the heights over their recorded ranges. Each block gives a lower and upper line in R for f. Require every lower line to lie below every upper line, with f ≥ 0 and 0 ≤ R < 1. The surviving interval bounds R. Since the lines decrease, their limiting values bound f.

For `δ = 2 atanh(R)` the half-period relation gives `m = k T²/(π²+δ²)` and `c = 2 k T δ/(π²+δ²)`. Vary k and T across their sensitivity ranges and include δ = π if it lies inside the interval when maximizing c. Bound sliding work by F times the summed turn-to-turn distance and linear work by c times the existing squared-speed integral. These are outer sensitivity bounds. Passing the checks does not prove that every endpoint can be realized by one trajectory. The bounds carry no statistical coverage guarantee.

## Evidence

In the review ZIP, `manifest.json → mechanical_loss` contains the version, status, assumptions, experiment kind and local results. Match `linear_run` and the half-open row range `[start, stop)` to `energy_loss` and `linear_damping` for the turns, timing and input ranges. The manifest stores force in N, work in J, effective mass in kg and linear loss in N·s/m. The dry correction and fluid-only coefficient remain null. The calculation adds no invented per-row forces and leaves the original CSV, selection, recovery and trial decisions intact.
