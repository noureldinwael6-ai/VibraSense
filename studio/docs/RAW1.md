# RAW1 continuous recording · M8.1B

## Sampling diagnostics in new exports

In `metadata.json`, `sampling_timing.tick_hz` uses the intervals between attempted reads. `fresh_xyz_hz` uses fresh-vector intervals from the first fresh tick through the last, including intervening stalls. Neither measures the chip’s internal conversion rate. Compare `fresh_rows` with `rows` to identify missing coverage at either end.

`tick_jitter_us` is the population standard deviation of tick intervals, including long gaps. Rates need two applicable observations and jitter needs two intervals. Unavailable metrics are null. A normal timer rollover is unwrapped. Duplicate or backward timestamps increment `clock_discontinuities` and suppress aggregate rates and jitter. `max_tick_gap_us` and `max_fresh_gap_us` only compare times within a clock segment. Partial receipts describe the verified prefix only.

**M8.1C update.** See [Magnetic evidence](M8_SENSOR.md) for the negotiated EVID1 extension, register compatibility checks, temperature freshness, reference markers, integrity checks and partial exports. The following describes the base RAW1 transport.

## Operating the development build

Run `Start VibraSense Dev.bat`. Use **Sensors & distance → Continuous raw recording** with a confirmed, commissioned board advertising RAW1. The source sketch includes this extension. Its presence on a connected board must be negotiated. The demo and the ordinary M7.1 executable cannot demonstrate this protocol. The recorded tests use simulated peripherals.

**Start raw recording** needs no equilibrium, stretch, experiment, calibration or release cue. The PC saves the sequence as it arrives. **Stop and save** stops acquisition and drains the board. Download the CSV from the same panel. A saved transfer can contain timing gaps, invalid rows or a recording that stopped early. It never counts as an accepted trial. Existing guided releases still use their original reference checks.

If reception fails, keep the board powered. With the same PC profile and port, select **Resume transfer**. Studio checks the boot, recording number, contiguous local prefix and retained buffer before sending any ACK. A pending run can still be recording. Stop it after reattaching. Opening USB can reset some boards. Unacknowledged RAM cannot survive a power loss or reset. Preserve the journal if the board changes. Legacy VS5.0/5.1 boards without RAW1 can only use the legacy acquisition and recovery paths. VS5.4 is unsupported.

## Transport budget and bounds

The previous ESP32 build used 63,380 bytes of static RAM. The [new build](../../evidence/m8/1b/board-build.log) uses 102,492 of 327,680. A separate 3,200 × 12-byte ring costs 38,400 bytes and preserves the entire legacy capture. The 225,188 bytes remaining at link time are shared by runtime allocations and stacks. Actual free heap and worst-case latency need bench tests.

All three archived water exports average 100.007 Hz with 10 ms median spacing. These historical timestamps inform the nominal 100 Hz design. See [budget results](../../evidence/m8/1b/budget.json). At 115200 baud 8N1, 11,520 bytes/s are available per direction. Counting both directions against one budget, a 24-row exchange needs at most 731 bytes, about 26.44% at nominal rate. A 16-row exchange leaves about 113 ms per batch for storage, turnaround and scheduling. Host pacing waits 85 ms only when caught up. A backlog drains without that wait.

The board sends one bounded reply at a time, limited by UART write space between acquisition ticks. It retains each sample until the host acknowledges its durable prefix. From empty, a stalled link has approximately 32 s at 100 Hz before the ring fills. An existing backlog shortens that window. At capacity the board stops with FULL, retaining the last row. LIMIT stops at the 32-bit sequence limit. These reasons are distinct from a user stop. No automatic restart or overwrite.

## Wire contract

RAW1 adds a token to the existing M1 CAPS reply under VS5.1. Existing HELLO, STATUS, ARM and legacy data frames keep their formats. Each ASCII line ends with LF. FNV-1a 32-bit covers all ASCII before the last separator. The checksum is eight lowercase hex digits. It detects accidental corruption and provides no authentication.

```text
VS5|transaction|RAW1|verb|boot|recording|ack|checksum
VS5|transaction|RAW1|boot|recording|state|reason|base|tail|hex_samples|checksum
```

- The boot token comes from CAPS. Transactions use the existing sequence matcher. Recording numbers start at 1 and increase within that boot. INFO uses the current boot and zero recording and ACK. It reports IDLE, LIVE, STOPPED or SAVED. A reply with no payload has an empty sample field.
- START takes the next recording number and ACK zero. Repeating the current ID returns its state. Old IDs, skipped IDs and attempts to replace a pending session are rejected. STOP for the current ID freezes the tail. Both commands tolerate a lost reply.
- PULL carries the first index still needed. It acknowledges all smaller indices. The board rejects ACKs outside the already offered range. The response starts exactly at that index and contains the next min(24, tail − base) samples. The exclusive tail is the number produced at framing time. A missing, corrupt or displaced reply never advances the local prefix. Three attempts per operation use fresh transaction numbers. A transport exception interrupts the receiver for explicit recovery.
- Each sample is 24 hex digits encoding big-endian `uint32 micros, int16 bx, by, bz, uint8 sensor status, uint8 validity`. Sequence is base plus row offset. Original ticks and signed counts are stored even for invalid flags. Interpret counts only with their flags. Legacy sensor semantics remain under review in M8.1C.
- CLOSE acknowledges the exact final tail only after the PC has exported the committed rows and metadata. The board must be stopped. Duplicate CLOSE is safe. No transfer command modifies the legacy capture.

## Evidence and recovery

The selected profile contains `experiments/_raw1/<boot-hex>-<recording-hex>/`, included in full backups. Keep the source profile. The SQLite journal stores origin, per-batch bytes, SHA-256 digests and retry/interruption events. Each batch uses a synchronous transaction before ACK. Reopening verifies every packet and its index before resuming. A missing prefix, changed identity or damaged journal blocks further acknowledgements. An interrupted journal may contain only a verified prefix.

`raw.csv` preserves the sequence and raw 32-bit clock. Positive modulo differences below half the clock range unwrap crossings. Zero or ambiguous backwards differences start a new segment with no inferred interval. A gap above 15 ms (1.5 nominal intervals) is flagged, with no inserted samples. `metadata.json` distinguishes transfer completion, stop reason, timing flags, invalid rows, wraps and the CSV SHA-256 checked at download. Duplicate publication requires byte-identical evidence.
