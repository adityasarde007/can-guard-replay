# Compare a measured run

Use an isolated lab setup and a schedule you control. This guide describes a
measurement protocol. The repository contains no hardware measurements.

## 1. Freeze a baseline

Choose one schedule, guard, bit rate, payload set and deadline convention.
Save the firmware version, controller queue policy, clock resolution and run ID
with your private logs. Generate the predicted order before collecting data.

```sh
python3 can_guard.py example.csv --guards 540 --timeline timeline-540.csv
```

For periodic traffic add the same `--horizon-us` to both commands. Ensure the
sender uses the [documented guard rule](MODEL.md#scheduling) for a fair comparison.

## 2. Capture independently

- Assign `input_order` before arbitration, using the release identity in the
  schedule. For recurring traffic, use the expanded sequence in the timeline.
  A peer needs its own way to associate each transmission with that identity.
- On each sender, timestamp when the frame becomes ready and when occupancy
  ends. Use the same monotonic clock for both timestamps. Account for wrap.
  A queue insertion or successful driver call alone cannot establish completion.
- Match the model endpoint. If the device reports end of frame before
  intermission, account for that difference explicitly and document the
  conversion. Measure or bound interrupt latency. Record any deadline convention
  changes before comparing a new run.
- Keep the runs separate. Save raw logs privately, including failures, late
  wakeups, lost messages, overflow, retries and bus errors. Use independently
  observed data only. The predicted timeline is not a measurement.

## 3. Normalize one run

Create a UTF-8 file named `capture-540.csv` with the header below and one row
per scheduled frame. The two rows illustrate the format with **invented**
numbers. The full ten-frame example requires ten observations.

```csv
guard_us,input_order,can_id,response_us
540,2,0x100,550
540,1,0x600,1300
```

Use three hexadecimal digits after 0x. Response is the positive elapsed time
from readiness to end of occupancy in whole microseconds. Row order is free.
The checker rejects missing, duplicate and unknown sequence numbers, mismatched
IDs and inconsistent guard widths. It cannot independently verify the identity
of your hardware, the source schedule or the accuracy of your timestamps.

```sh
python3 compare_capture.py example.csv capture-540.csv --guard-us 540
```

## 4. Interpret the JSON

For each traffic kind compare predicted and observed misses. An unexpected
miss is a frame that met its simulated deadline but missed on the bench.
The mean and maximum absolute errors compare individual responses in µs.
A small mean can hide rare outliers, so inspect unexpected misses separately.

Repeat the measurement after restarting the bench. Keep raw runs and rejected
runs available for analysis. Share only anonymized results you have permission
to publish, with the schedule, measurement method and discrepancies explained.
