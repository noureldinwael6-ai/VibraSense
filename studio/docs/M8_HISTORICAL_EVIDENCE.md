# Historical evidence and provenance

Run **Start VibraSense Dev.bat** and choose **Advanced**. In **History**, replay a built-in recording and expand **Source details and limits**. Inspect signal quality to include the evidence in the downloaded ZIP. For a saved buffered trial, the details appear in preprocessing. In **Calibration library**, open a dataset to see its row counts by evidence class.

## What the labels mean

| Label | Evidence and restriction |
|---|---|
| Physically measured | Archived water counts, documented measured rows or original physical buffered samples with saved checksums. This describes origin only. It does not confirm freshness, accuracy, acceptance or suitability for the present rig. |
| Independently verified | Only a current approved signed ruler revision whose original training and independent held positions pass the M3 checks. The record specifies the setup, holdout IDs, checked travel and uncertainty. This does not certify a recording, a viscosity or the instrument. |
| Reported but unverified | Indexed document excerpts, scalar or transcribed reports, other unverified records and legacy physical trials without original input hashes. The report index supplies the original document digest. The application verifies the packaged index, without reopening the original document. |
| Synthetic | Simulated or demo input, including MathLab 11001. A simulation can have complete metadata and still carry no physical qualification. |
| Interpolated | Explicitly labeled modeled path rows. A path may also include measured anchors. The source class stays attached to each original data row. |
| Reconstructed | A bridge in the processed signal. Only the listed processed rows and columns carry this label. The original CSV stays unchanged. |

Plans and unsupported positions carry a separate label. Mixed datasets retain groups by class, session, profile and trial. Row indices start at zero after the CSV header. Shared observations across different files cannot establish independent replication. Classification never writes a calibration, activates a profile or changes acceptance.

## Conditions and checksums

Water batch 1 includes distinct last and fault exports. Batch 2 has its own identifier. The historical report `VibraSense6_Calibration_Report(1).md` describes a change in starting position without a measured stretch or temperature. That context appears only if the report matches its M7 digest. Neither batch supplies a measured stretch or temperature for comparison.

The optional condition check uses a second saved recording as context. It checks recorded batch, geometry, temperature, stretch, sensor configuration and firmware. Different known values produce **incompatible**. Missing information stays listed even when another field differs. **Unknown** means the available conditions cannot establish a match. **Recorded conditions match** covers only the fields checked, with exact equality. No tolerance, physical equivalence or automatic pooling is implied. Time-dependent register readout timestamps are excluded.

## Read-only local access

| GET route | Scope |
|---|---|
| `/api/history/evidence/recording/{id}` | One built-in replay ID or stored buffered trial ID |
| `/api/history/evidence/dataset/{id}` | One calibration member identified by its SHA-256 |
| `/api/history/evidence/ruler/{id}` | One active signed ruler revision identified by its content digest |
| `/api/history/references?query=damping%20viscosity` | Up to two bounded excerpts from the frozen research index |

Append `?current={recording_id}` to an evidence route for the condition check. For example, `/api/history/evidence/recording/water_batch1_last?current=water_batch2_last` reports a batch mismatch and unknown quantitative conditions. The lookup accepts registered IDs only. It takes no user-supplied file path or classification.

The ZIP's `manifest.json → source → evidence` binds the classification to both review stages. The source `sha256` identifies original bytes or the ruler revision. The separate `evidence_sha256` covers the versioned interpretation before optional context is attached. A damaged recording, catalog member or index is refused. If only the secondary campaign or apparatus context is stale, preprocessing can still display the source with classification withheld. See [Compare a saved release with history](M8_HISTORICAL_COMPARISON.md) for the paired review and its restrictions.
