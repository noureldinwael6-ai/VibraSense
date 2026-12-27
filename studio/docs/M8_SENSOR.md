# Magnetic evidence · M8.1C and M8.1D

## Operator guide

Use [Record, review and repeat](M8_WORKFLOW.md) to connect a sample and its apparatus to one continuous recording.

Use [Recording limits and Review release](M8_RELEASE.md) to configure the capture window, inspect automatic onset estimates and correct event rows after saving.

For the M8.1 checkpoint, use the [short full-stroke test procedure](M8_1_BENCH.md) with a confirmed board and explicit recording permission.

Use **Start VibraSense Dev.bat → Sensors & distance**. The register summary is a compatibility check. Confirm the physical part separately. On a commissioned RAW1 board, start a raw recording before placing reference marks. [Equilibrium and signed hold marks](M8_REFERENCES.md) preserve intervals for review, including at high fields. **Mark release** records operator intent. These actions do not command a hold, certify equilibrium or infer release time. Stop and save to download the CSV or **Evidence ZIP**. Neither recording nor marking creates an accepted trial.

**Saved and interrupted recordings** works offline in the current profile. After a transfer failure keep the board powered. Resume on the same port, boot and PC profile if the board still holds the run. Export the verified prefix to inspect an interruption without acknowledging or altering the board. Report power loss only if observed. The original ledger stays intact. A changed boot can make the unacknowledged suffix unrecoverable. A partial export is never extended or promoted to a completed run.

## Check sensor and recording

After stopping and saving, choose **Check sensor and recording** on **Sensors & distance**. This read-only check uses the existing connection. Leave any pending transfer powered and resume it before troubleshooting.

- **Initialization and live sample** compare the firmware's sensor flag at handshake with its latest status. A missing fresh conversion, an I²C read failure and a rejected sample have different meanings. Wiring, supply and shared LCD bus issues are possibilities only. Verify the installed part separately.
- **Board restart** reports the last boot ID change or startup banner observed on this connection. A timeout, counter wrap or sampling gap cannot establish the cause of a reset. Disconnecting clears the session observation.
- **Connection settings** are the register snapshot supplied during identification. **Start settings** belong to the indicated EVID1 recording. The check does not reconfigure the sensor. A conflicting connection profile suppresses the preliminary viscosity review indication. You can still preserve diagnostic recordings.
- **Recording checks** require a matching sealed archive for the saved board run. The app checks the origin, row count, metadata, CSV and event digests. Preserve the journal if verification fails. Legacy RAW1 combines read errors. EVID1 separates status failures and incomplete axis reads.
- **Observed rates** use the recorded sensor timestamps. Compare the fresh XYZ rate with the observed sampling rate. The 200 Hz conversion setting and 100 Hz sampling target are separate. A clock break withholds whole-run rates. The longest intervals then describe adjacent observations within uninterrupted segments. Inspect the CSV for gaps over 15 ms and check the skip flags before interpreting a run.

## Register contract and physical limits

The implementation follows the manufacturer's [QST QMC5883L Rev B datasheet, sections 7.1 and 9.2](https://www.qstcorp.com/upload/pdf/202512/13-52-04%20QMC5883L%20Datasheet%20Rev.%20B.pdf#page=18). It retains the earlier setting of control register 1. The older VS5 HELLO frequency describes the **host sampling target of 100 Hz**, separate from sensor conversions.

| Evidence | Interpretation |
|---|---|
| 7-bit address 0x0D, register 0x0D | Expected ID 0xFF. Shared addresses, clones or a floating bus make this insufficient for chip identification. Reject failed reads, unexpected IDs or implausible control registers before initialization. |
| Register 0x09 = 0x1D | Bits 7–6 select 512 oversampling, bits 5–4 ±8 G, bits 3–2 200 Hz conversions, bits 1–0 continuous mode. No automatic range adjustment. |
| Registers 0x0A and 0x0B | Read control 2, reject reset or pointer rollover, verify set/reset period 1. The initial setup is separate from subsequent read-only RAW1 start checks. A mismatch yields explicit missing attempts. |
| Status 0x06 | DRDY bit 0 indicates new data. OVL bit 1 reports overflow. DOR bit 2 indicates a skipped conversion, potentially expected at the configured conversion-to-poll ratio. It neither identifies an exact missing count nor invalidates a fresh current XYZ by itself. |
| Registers 0x00–0x05 | X, Y and Z in low-byte-first signed 16-bit pairs. Digital endpoints −32,768 and +32,767 are flagged independently of OVL. An endpoint warrants review and does not establish a calibrated linear range. |

Before claiming real identification, record the actual part marking, board/firmware revision, address, ID and control readbacks, then compare observed status changes and fresh sample cadence with the documented profile. Verify range and linearity independently across the operator's full stroke. The physical sensor is below the beaker. No physical chip, configuration or range was established at this checkpoint.

## Negotiated extension and storage

[RAW1](RAW1.md) legacy commands retain their framing. EVID1 in CAPS enables two new checksummed RAW1 verbs. CONFIG with recording zero reports the current profile snapshot. CONFIG with a matching recording returns its frozen MAG1 data including boot, recording, ID, registers 09/0A/0B, configuration time, temperature-read availability, read timestamp and raw temperature. A missing register uses −1. A changed configuration cannot be merged on resume.

EVID1 pulls use the same ACK and sequence rules as PULL. The EVID1 response adds one byte to each 12-byte sample. Values 0–6 count the received axis bytes, 254 signals a failed profile check and 255 a failed status read. Only complete low/high pairs are decoded as axes. An odd byte survives in `axis_bytes_le`. Wire fields retain exact transmitted numbers, including any placeholder zeros. Invalid axes and unavailable status stay blank in enhanced observation columns. Legacy RAW1 has no byte count. Its original numeric fields remain available for old consumers and its validity code must be consulted. A failed all-zero attempt has blank observation axes. No last-value substitution.

- The on-board timestamp is the attempted read time. Each row retains its sequence and raw clock. The independent temperature read uses the completion timestamp, never the capture timestamp. While RAW1 pauses temperature updates, the last pre-run value is identified by its original clock. The CSV stops reporting it as recent after five seconds or a clock discontinuity. A missing or invalid reading remains unavailable. This freshness rule is an engineering policy.
- `fresh_xyz` tests the current conversion. `inside_legacy_model_envelope` is a conservative screen, never a scientific pass. The review heuristic POSSIBLE_NONLINEARITY requires at least four identical strong-axis values and at least 64 counts of change on another axis. It resets across gaps. It cannot prove clipping or nonlinearity.
- Operator events store PC UTC and a lower bound from the latest committed sample. Automatic events include first sample, flag transitions, timing discontinuities and the last tick. The marker stream includes transfer retries and interruption reports. Sequence/timestamp anchors take precedence over file order.
- The journal commits before ACK. Enhanced packet rows, frozen settings and events have update/delete guards. SHA-256 checks precede resume and export. The CSV, event ledger and metadata are published without replacing an existing artifact. The metadata digest binds the file digests. This detects accidental changes but cannot authenticate a malicious rewrite of all files. Keep independent backups.
- `transfer_complete` reports whether every retained row reached disk. `session_complete` denotes a nonempty operator-ended run. Neither implies uninterrupted sampling. Inspect `loss_indicators`, `continuous_timebase`, flags, and `unknown_tail`. A full buffer marks early termination even when every retained tick reached disk. A damaged journal permits a separate read-only export through the last contiguous verified packet. Resume remains blocked on corruption.

## Threshold audit

[Baseline matches](../../evidence/m8/1c/thresholds.json) cover executable source, including the implicit ±17,999 import restriction. Unrelated parameter bounds and constants are included for reproducibility. Archived releases and datasets are untouched.

| Layer | Decision |
|---|---|
| Firmware, static holds, acquisition and ruler snapshots | Removed magnitude-only acquisition vetoes and the near-rail 32,760 approximation. Preserve the original independent stability and movement gates on legacy holds. RAW1 markers require no hold qualification. |
| Device checks, UI and local scientist | Report 18,000 as a legacy applicability advisory. No stop instruction at 24,000. The historical fault recording peaks at 24,380 and reports zero in every status field. Its status interpretation and linearity remain unverified. Retain the rejection and report FIELD_RANGE without claiming overflow. |
| Ruler, library, M3 import and position | Signed samples can be archived through the full wire domain. Strong points remain diagnostic. Exclude them from ruler training and block approval when a held-out check is out of domain. Withhold extrapolated positions. The historical 30,000-count fallback is also a model limit. |
| Guided analysis, M2, V6, joint matching, twin and MathLab | Keep conservative out-of-domain exclusions or warnings on derived quantities. Distinguish device rejection, OVL and digital rails from a strong count. A count of 24,000 alone no longer generates a clipping diagnosis. Interpolated analysis traces remain separate from observation evidence. |
| FINAL4 | Preserve the versioned 24,000 and 32,760 legacy comparison rules for native parity. FIELD_FAULT remains a legacy diagnostic. It cannot establish clipping in the host or veto raw acquisition. |
