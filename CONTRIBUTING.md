# Contributing to CAN Guard Replay

A small schedule that exposes a timing error is especially useful. Start with
[the model](MODEL.md) and reduce the schedule until the discrepancy disappears
if you remove one more frame.

## Report a problem

Open an [issue](https://github.com/adityasarde007/can-guard-replay/issues/new)
with a synthetic CSV, the exact command, Python version, expected order and
observed output. For timing differences include the first unexpected start
time and your arithmetic. Remove personal, proprietary and vehicle data.

## Submit a change

1. Create a branch from current main. Keep changes focused on one behavior.
2. Run `python3 -m unittest discover -v` from the source directory. Windows
   users can substitute `py -3`. There are no test dependencies.
3. Add a regression case and check the existing examples. Scheduling changes
   must agree with the independent microsecond reference in `test_can_guard.py`
   or document the revised rule and update both implementations.
4. When changing the chart, run `python3 can_guard.py example.csv --svg run.svg`.
   Inspect the result, replace `example.svg` with that file and rerun the tests.
5. Open a pull request with the problem, the fix and how you verified it.

The example outputs are synthetic. Keep experimental results distinguishable
from simulation and include enough detail to reproduce any reported measurement.
