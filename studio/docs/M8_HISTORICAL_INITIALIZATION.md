# Starting a magnetic fit from history

Run **Start VibraSense Dev.bat** and choose **Advanced → History**. Open an experiment with buffered releases. In **Compare with history**, choose a selected release and one historical recording, then **Compare recordings**. Read the [comparison limits](M8_HISTORICAL_COMPARISON.md) and the source details for both recordings.

1. Under **Fit a damped sinusoid**, leave the box clear and choose **Fit selected release** to use its own timing.
2. When both releases support a frequency comparison, check **Try the historical starting frequency** and run the fit again. The application shows the proposed frequency in Hz. Changing the option clears the previous fit.
3. Check the actual start, source ID and reason in the result. The ordinary frequency remains visible for comparison. **Download fit JSON** saves the selected window, source evidence, initialization and solver decision separately from the comparison JSON.

## What the option changes

The selected release must independently support a damped sinusoid in the existing quick review. A historical start additionally requires a matching [verified comparison](M8_HISTORICAL_COMPARISON.md), supported magnetic frequencies on both sides and observed turns on the weighted magnetic coordinate of the selected release. The historical frequency must be within 10% of local timing, using the existing timing tolerance. The server recovers the historical value from the selected source. A client cannot supply a number to the optimizer.

Only the initial frequency in the numerical solver changes. The local release still determines the initial sine and cosine coefficients, offset, decay rate, time window, noise scale, frequency bounds and every residual. The fit is checked against the original local timing and envelope. A rejected candidate leaves the local quick decision intact. A different starting point may lead to a different solution. Agreement between starts does not independently validate the model.

The fit describes a magnetic waveform. Frequency is in Hz and amplitude decay in 1/s. Neither the starting point nor the fitted decay qualifies mechanical damping, viscosity or instrument accuracy. No trial acceptance, sample report, ruler approval, calibration or saved data is changed.

## Refusals and provenance

- If the pair cannot support a frequency comparison, only the ordinary option is available. Archived water batches lack required conditions. Synthetic traces and reconstructed rows cannot supply this historical start.
- If the historical evidence is unavailable, incompatible, changed since review or outside the timing tolerance, an eligible selected release uses its ordinary start. Compare the pair again after any evidence change.
- A missing or damaged selected input prevents a fit. History cannot supply a missing local model. If the quick review supports no damped sinusoid, the result explains why the fit is withheld. Use the regular signal review for other models.
- The read-only GET route `/api/experiments/{id}/history-fit?trial={id}` checks the selected trial. To request a historical start, add `&historical={recording}&comparison_id={reviewed_id}`. The server rechecks the pair and returns the decision, source hashes, current fit window with zero-based start and exclusive stop, diagnostics and `fit_id`. Adding `&download={fit_id}` recomputes the result and requires the same identifier before exporting. No measurements are pooled.
