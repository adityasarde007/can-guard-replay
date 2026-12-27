# CAN Guard Replay

How much delay does a routine frame add if it starts just before an urgent one?
This small Python tool replays a CSV of scheduled releases on one Classical CAN
bus. Compare guard windows, count deadline misses and export a timeline you can
inspect in a spreadsheet. Runs offline using the Python standard library.

## Try it

From this directory, run the following commands with Python 3.9 or later.
On Windows, replace `python3` with `py -3` if needed.

```sh
python3 can_guard.py example.csv
python3 can_guard.py example.csv --guards 0 200 540 1080 --timeline timeline.csv
python3 can_guard.py example.csv --guards 0 540 --json
python3 -m unittest -v
```

The bundled ten-frame example is **synthetic**. Each row uses an illustrative
540 µs bus occupancy budget. The results below come from the default run.

| Guard (µs) | Urgent misses / 4 | Routine misses / 4 | Peer misses / 2 | Longest routine wait (µs) |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 3 | 0 | 0 | 760 |
| 540 | 1 | 2 | 0 | 2740 |
| 1080 | 1 | 3 | 0 | 2740 |

At 800 µs the routine frame can start immediately with a zero guard. It occupies
the bus until 1340 µs. The urgent request at 1000 µs therefore finishes at
1880 µs, taking 880 µs against a 700 µs deadline. With a 540 µs guard the
routine frame waits, so the urgent frame finishes at 1540 µs.

Why is there still an urgent miss? Look at the peer arriving at 2950 µs.
Its transmission can occupy the bus until 3490 µs even when the local sender
holds back. Widening the guard to 1080 µs delays another routine frame at
8200 µs without improving the urgent count. These outcomes depend on the
release times and deadlines in this example.

## Prepare a schedule

Use UTF-8 CSV with the following header. Times are whole microseconds.

```csv
release_us,can_id,kind,duration_us,deadline_us
800,0x600,routine,540,1500
1000,0x100,urgent,540,700
```

| Column | Meaning |
| --- | --- |
| `release_us` | When the frame becomes ready to send, relative to a common origin. Zero is allowed. |
| `can_id` | Hexadecimal 11-bit identifier from `0x000` through `0x7FF`. Use one kind per ID. |
| `kind` | `urgent` for a predictable local release, `routine` for deferrable local traffic, or `peer` for other nodes. |
| `duration_us` | Positive bus occupancy through the next arbitration opportunity. Include any spacing you want to model. |
| `deadline_us` | Positive time budget from release to the end of occupancy. Exact equality counts as on time. |

Use sender-side ready times. A receive-only CAN trace usually records frames
after arbitration, so using those timestamps as releases will hide queueing.
Choose durations appropriate for your bit rate and frame format.

## Scheduling and output

1. A local routine frame cannot start during the interval
   `[next urgent release - guard, next urgent release)`. A zero guard disables
   this rule. Overlapping windows can keep routine traffic waiting.
2. At each free bus instant, the smallest eligible identifier wins. Ties go to
   the earliest release and then input order. Once started, a frame runs to
   completion. A waiting peer can use the bus during a local guard.
3. The simulator advances to the next release when the bus would be idle.
   All released frames eventually drain after the last input.

The table and JSON group frames by guard and kind. `max_wait_us` measures the
longest wait before starting. `p95_us` (nearest rank) and `max_us` measure
response from release through the end of occupancy. For small samples p95
often equals the maximum. A timeline uses one-based input order, a missed
flag of 0 or 1 and one row per frame per distinct guard. Choose a new output
path each run to protect previous results.

## Boundaries and validation

The model assumes perfect knowledge of future local urgent releases, a common
clock, a finite queue of input events, unlimited buffering and immediate
arbitration. It abstracts controller mailboxes and accepts fixed durations
instead of calculating bit stuffing. It omits retransmissions, errors,
clock drift, extended IDs and CAN FD. It neither connects to hardware nor
provides a worst-case timing guarantee.

Tests cover simultaneous releases, boundary conditions, deadline equality,
malformed schedules and export behavior. A separate microsecond-step
reference scheduler checks 250 reproducible, randomly generated cases.

For background, see [Texas Instruments, Introduction to the Controller Area
Network (CAN), section 4.1](https://www.ti.com/lit/an/sloa101b/sloa101b.pdf)
on identifier arbitration. The local guard is an experimental sender policy.

## Contributing

For a timing discrepancy, include a minimal synthetic CSV, the command,
the expected transmission order and the observed output. Remove private
data from examples. For changes to scheduling, add a regression case and
run the test command above.

Released under the [MIT License](LICENSE).
