# Offline scientific assistant

## Experiment v2 Windows ZIP

The verified package includes its own CPU runtime and Qwen 3.5 0.8B. No installation or download is required. Keep the extracted folder together. Select **Use local qwen3.5:0.8b** and ask about a completed result. Studio starts its private service on `127.0.0.1:11435` for the request and verifies the model digest. The green selection shows which evidence the model chose. The report and its values always come from Studio.

Normal admission requires 2 GiB free. When eligible, **Retry Qwen with less memory** submits the same question once with a 2,048-token context and a smaller batch. It requires 1 GiB free RAM, at least 7 GiB total RAM and 4 GiB available Windows commit. If memory is low, close unused applications first. Strict offline mode disables both paths. If model verification fails, extract a fresh copy to a readable local folder. The source setup instructions below apply to development installations.

## Ask about an experiment

1. Open **Experiments & exports**. Select **Explore synthetic case 11001** to practise, or replay a recording and choose **Compare models**. The guided release review also offers **Compare models**.
2. Choose **Explain my result** for a report from the current comparison. **Why was trial rejected?** inspects capture flags and the saved disposition. **Show raw XYZ** returns to the actual recorded axes. **Source JSON** downloads the analysis with masks and model outputs.
3. Select **Full analysis** or **Research methods** in the comparison window for conditional results. Choose **Compare mathematical models** to inspect the candidates, units and ranges. A new analysis opens a new conversation. **Refit field response** explicitly repeats the bounded magnetic fit.
4. Ask a question about damping, uncertainty, a reported fault or a source. Open a local reference to see its page or section, short excerpt and SHA-256. The chat keeps six turns on screen. Only the current and immediately preceding questions enter optional model selection.
5. In **Calibration hub**, evaluate a registered sample or compare stroke information. Ask **How should I calibrate next?** below that result. On the **Scientific digital twin** page, ask about the computed comparison and step sensitivity below the response plot.

The report always displays the source decision. A trial can be accepted for acquisition while physical viscosity remains withheld. Archived water counts can reveal clipping even when the status mask reports zero invalid ticks. A simulated result stays a simulation. The assistant reads saved calculations and suggests follow-up checks. The operator controls acquisition, model fitting and calibration approval.

## Optional local model on Windows

Studio starts in deterministic mode. Turn on **Use local Ollama for follow-up tools** for a question to request evidence selection. A verified selection highlights one or two additional or existing findings. Studio constructs their wording and numerical values from the result. **Stop** cancels the streaming request. A missing model, busy runtime, invalid response, timeout or available memory below 2,048 MiB leaves the local Studio report available.

Run these PowerShell commands at the project root. The first inspects the local runtime and records a setup log under `%LOCALAPPDATA%\VibraSenseCodex\setup`. Use the second only to request an installation.

```powershell
& '.\Setup Offline Assistant.ps1'
& '.\Setup Offline Assistant.ps1' -Install
```

The opt-in setup checks disk space and uses the official user-scope Ollama package from WinGet if the runtime is missing. Allow about 7 GiB for a new setup including the model. Start Ollama and rerun setup if the local server is still starting. The script reuses an existing local tag. A first download needs connectivity. The application accesses only the loopback API at `127.0.0.1:11434`. The Ollama documentation also describes disabling cloud functionality across the local installation. [Windows installation](https://docs.ollama.com/windows) · [WinGet package](https://github.com/microsoft/winget-pkgs/tree/master/manifests/o/Ollama/Ollama) · [Local-only configuration](https://docs.ollama.com/faq)

The Windows acceptance host used Ollama 0.40.22 and the local tag `qwen3.5:0.8b`. The installed model occupies 1,322,069,277 bytes. Its registry digest was `de63045f29755d4721c09d54c9b45c2dadb644f4fd7d604d4cac90d96049971c`. A tag can change. Compare your setup log before reproducing this test. The model lists Apache 2.0 and the Ollama repository lists MIT. Both components remain separate from the VibraSense checkout. [Qwen3.5 model tags](https://ollama.com/library/qwen3.5) · [0.8B model license](https://ollama.com/library/qwen3.5:0.8b) · [Ollama license](https://github.com/ollama/ollama/blob/main/LICENSE)

For an offline transfer, stage the official Windows installer and a verified model library on a connected machine. Use a dedicated empty Ollama model directory on that machine, set the user variable `OLLAMA_MODELS` to it, restart Ollama and pull the single tag. After Ollama exits, copy the complete directory including manifests and blobs. On the offline host install Ollama from the staged installer, exit it, point `OLLAMA_MODELS` to the copied directory and restart it. Run the inspection command above and compare the full digest to the source machine. Keep any prior model directory intact. Ollama also documents importing compatible model formats. [Model storage](https://docs.ollama.com/windows) · [Import documentation](https://docs.ollama.com/import)

## Reproduce the CPU probe

With the workspace Python environment and local model installed, close memory-intensive programs first. The following explicit diagnostic uses one synthetic case and makes one real model request even on a machine below the normal automatic memory threshold. The probe requests immediate model unload. On the acceptance machine the lowest sampled available memory during inference was 330 MiB.

```powershell
.\.venv\Scripts\python.exe -B tools/m5/probe.py
```

The model receives a compact evidence summary and selects only tool names under a JSON schema bound to the current result. Untrusted excerpts are quoted as source text. Raw archives, file paths for tool execution, arbitrary functions and model-authored quantities are excluded from the output schema. Studio uses one local generation at a time with 4,096 context tokens, 96 generated tokens, two CPU threads and a 45-second deadline. [Ollama chat API](https://docs.ollama.com/api/chat) · [Structured output](https://docs.ollama.com/capabilities/structured-outputs)
