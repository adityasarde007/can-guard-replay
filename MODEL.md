# Model and file formats

## Single releases

Use UTF-8 CSV with this exact header. All time fields are whole microseconds.

```csv
release_us,can_id,kind,duration_us,deadline_us
800,0x600,routine,540,1500
1000,0x100,urgent,540,700
```

| Field | Meaning |
| --- | --- |
| release_us | Earliest ready time on a common clock, starting at zero or later. |
| can_id | Standard hexadecimal data-frame ID from 0x000 to 0x7FF. Assign each ID to one kind. |
| kind | `urgent` for predictable local releases, `routine` for deferrable local frames, `peer` for other nodes. |
| duration_us | Positive bus occupancy until the next arbitration opportunity. Include the spacing used by the model. |
| deadline_us | Positive budget from release through the end of occupancy. Equality is on time. |

The simulator sorts by release time. Input order is the one-based data row,
ignoring the header and empty lines. Decimal identifiers are rejected to prevent
confusing 100 with 0x100. A UTF-8 byte order mark is accepted by both CLIs.

## Periodic example

For recurring traffic, replace `release_us` with `phase_us,period_us`.
A stream releases at its nonnegative phase and every positive period thereafter,
strictly before `--horizon-us`. Releases at the cutoff are excluded.
All included frames drain, even past the cutoff. No future traffic beyond the
cutoff is used for guards. This can affect the final few frames. Expand the
horizon and compare an interior interval when studying steady operation.

The [powertrain example](powertrain.csv) uses invented IDs and timing budgets
for an isolated simulation. They are not a vehicle specification.

| ID | Illustrative signal | First release (µs) | Period (µs) |
| --- | --- | ---: | ---: |
| 0x100 | Torque request | 1,000 | 5,000 |
| 0x600 | Local status | 800 | 5,000 |
| 0x280 | Speed estimate from a peer | 2,950 | 10,000 |
| 0x300 | Peer temperature | 5,850 | 15,000 |
| 0x500 | Local diagnostics | 9,500 | 10,000 |

Over 30,000 µs the input expands to 20 releases. With a 540 µs guard,
ID 0x600 waits at 5,800 µs. Peer 0x300 starts at 5,850 µs and finishes at
6,270 µs. ID 0x100 was ready at 6,000 µs, so its response is 270 + 540 =
810 µs. It misses the 700 µs deadline by 110 µs. This repeats at 21,000 µs.
Change the phase of 0x300 in a copy and check whether the two misses move.

After expansion, `input_order` counts releases sorted by time, with source row
order breaking ties. To limit accidental expansion the tool accepts at most
one million periodic releases per invocation. Use shorter windows for exploration.

## Scheduling

1. Advance to an idle bus instant and enqueue all ready frames.
2. Find the first local urgent release strictly after that instant. Hold local
   routine starts over the half-open interval `[next release - guard, next release)`.
   A zero guard disables holding. A later release can extend the hold.
3. Among eligible frames the lowest numeric ID wins. Equal IDs use earliest
   release and then input order. The traffic kind never overrides arbitration.
   If only held traffic is waiting, advance to the next release, including peers.
4. Run the winner to completion. A higher priority frame arriving during
   occupancy must wait until arbitration resumes.

The guard is a local scheduling experiment. See [Texas Instruments, Introduction
to the Controller Area Network (CAN)](https://www.ti.com/lit/an/sloa101b/sloa101b.pdf)
for the underlying identifier arbitration. The simulator uses two priority
queues and advances from event to event. Sorting and processing N releases
take O(N log N) time and O(N) working memory per guard.

## Outputs

- `--guards 0 200 540` evaluates distinct widths in the order supplied. Defaults
  are 0, 540 and 1080. Each run starts with an idle bus and empty queues.
- `--json` writes a list of summary records. `--by-id` groups by numeric ID
  instead of summing by kind. Each group includes the frame count, misses,
  nearest-rank p95 response, largest response and largest wait.
- `--timeline PATH` exports one row per transmission per width in bus order.
  Wait equals start minus release. Response equals end minus release. A miss
  is 1 when response exceeds deadline and 0 otherwise.
- `--svg PATH` draws a common elapsed-time scale relative to the first input
  release. Narrow frames may omit labels. Use CSV for precise timing or more
  than 10,000 bars across all guards.
- `--fail-on-miss urgent` checks every guard in the invocation. A missing
  requested class is an input error. A failed deadline check still emits
  its reports. Use `routine`, `peer` or `any` for other checks.

## Scope

The model covers Classical CAN standard data frames from sources with distinct
IDs. Repeated releases of one ID belong to the same stream. It assumes an
ideal common clock and predictable local urgent releases. Frame lengths,
bit rate, stuffing and intermission are represented by the input occupancy.
There is no automatic bit-level calculation, mailbox policy, error recovery,
retransmission, CAN FD, remote frame or extended identifier support.

Use sender release times. Receive timestamps already contain arbitration and
queueing effects, so replaying them as releases hides part of the delay.
