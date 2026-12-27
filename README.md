# CAN Guard Replay

**Can a short pause before an urgent CAN message prevent a missed deadline?**
Replay a traffic schedule, change the pause and see which messages benefit or
wait longer. This offline Python simulator models one Classical CAN bus with
11-bit data frames. It runs without a CAN adapter or third-party runtime packages.

[Run the examples](#quick-start) · [Model and CSV reference](MODEL.md) ·
[Compare a bench capture](BENCH.md) · [Contribute](CONTRIBUTING.md) · [MIT license](LICENSE)

![Three simulated schedules. At 540 microseconds, urgent misses fall from three to one while two routine frames become late.](example.svg)

## Quick start

Download and extract the [source ZIP](https://github.com/adityasarde007/can-guard-replay/archive/refs/heads/main.zip).
Open a terminal inside the extracted directory. Use Python 3.9 or later.
On Windows, use `py -3` in place of `python3`.

```sh
python3 can_guard.py example.csv
python3 can_guard.py example.csv --timeline timeline.csv --svg run.svg
python3 can_guard.py powertrain.csv --horizon-us 30000 --by-id
```

Open `run.svg` in a browser to inspect the chart. Hover over a bar for its
release, start, completion and deadline. The red triangles mark late frames.
Open `timeline.csv` in a spreadsheet and filter `missed` to 1.
Use fresh filenames on subsequent runs. Existing files are protected.

## Reading the result

The ten frames in [example.csv](example.csv) are synthetic. In this example
each frame occupies 540 µs, including the gap before arbitration resumes.

| Guard | Urgent misses | Routine misses | Peer misses | Longest routine wait |
| ---: | ---: | ---: | ---: | ---: |
| 0 µs | 3 / 4 | 0 / 4 | 0 / 2 | 760 µs |
| 540 µs | 1 / 4 | 2 / 4 | 0 / 2 | 2,740 µs |
| 1,080 µs | 1 / 4 | 3 / 4 | 0 / 2 | 2,740 µs |

At 800 µs, a routine frame starts on an idle bus. It holds the bus until
1,340 µs. An urgent request released at 1,000 µs finishes at 1,880 µs,
exceeding its 700 µs budget by 180 µs. With the 540 µs guard, the routine
frame waits. The urgent request finishes at 1,540 µs and meets its deadline.

A local guard cannot stop traffic from another controller. At 2,950 µs a
peer can occupy the bus until 3,490 µs, delaying the urgent release at
3,000 µs. Making the guard wider costs another routine deadline without
reducing urgent misses in this schedule.

## Try a periodic workload

[powertrain.csv](powertrain.csv) models five fictional traffic streams.
Try the following command to compare four settings over 30 ms.

```sh
python3 can_guard.py powertrain.csv --horizon-us 30000 --guards 0 200 540 1080 --by-id --timeline timeline-ecu.csv
```

Check ID `0x100`. Its six urgent requests all miss at zero guard. At
540 µs, two miss. Peer `0x300` starts just before those two releases.
The largest wait for routine ID `0x600` increases from 0 to 1,010 µs.
The [worked example](MODEL.md#periodic-example) walks through both cases.

## Automate a check

```sh
python3 can_guard.py example.csv --guards 0 540 --json
python3 can_guard.py powertrain.csv --horizon-us 30000 --fail-on-miss peer
python3 -m unittest discover -v
```

The deadline check returns exit code **1** for a miss in the selected
traffic class, **2** for an input or output error and **0** on success.
Use `--fail-on-miss any` to check every class. Without a deadline check,
the program reports misses and exits normally.

For an optional command-line install, run `python3 -m pip install .` in a
virtual environment from the extracted directory. This installs `can-guard`
and `can-guard-compare`. Keep the example CSVs from the source directory.

## Limits

The simulator knows future urgent release times and assumes fixed occupancy,
unlimited queues and ideal arbitration. Real firmware can introduce scheduling
jitter, clock differences and controller buffer limits. Use the
[bench guide](BENCH.md) to compare an independently recorded run.

All example results are simulations. The tool sends no CAN traffic and provides
no worst-case timing guarantee. See [model assumptions](MODEL.md#scope) before
interpreting results.
