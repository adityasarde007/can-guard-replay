"""Compare one complete sender capture with a matching CAN replay."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from can_guard import KINDS, integer, read_csv, replay

CAPTURE_HEADER = ("guard_us", "input_order", "can_id", "response_us")


def compare(timeline, guard_us, stream):
    """Match by release identity, even when arbitration reorders transmissions."""
    reader = csv.reader(stream, strict=True)
    if tuple(next(reader, [])) != CAPTURE_HEADER:
        raise ValueError("expected header: " + ",".join(CAPTURE_HEADER))
    expected = {tx.sequence: tx for tx in timeline}
    groups = defaultdict(list)
    for row in reader:
        if not row:
            continue
        try:
            if len(row) != 4:
                raise ValueError("expected four columns")
            guard, number, can_id, response = (s.strip() for s in row)
            seq, actual = integer(number), integer(response)
            if integer(guard) != guard_us:
                raise ValueError("guard differs from --guard-us")
            if actual <= 0:
                raise ValueError("response_us must be positive")
            if seq not in expected:
                raise ValueError(f"duplicate or unknown input_order {seq}")
            tx = expected.pop(seq)
            if can_id.upper() != f"0X{tx.frame.can_id:03X}":
                raise ValueError(f"expected 0x{tx.frame.can_id:03X} at input_order {seq}")
            groups[tx.frame.kind].append((tx, actual))
        except ValueError as exc:
            raise ValueError(f"line {reader.line_num}: {exc}") from exc
    if expected:
        raise ValueError(f"missing {len(expected)} observations, first input_order {min(expected)}")
    result = []
    for kind in KINDS:
        samples = groups.get(kind)
        if not samples:
            continue
        errors = [abs(tx.response_us - actual) for tx, actual in samples]
        result.append(dict(
            guard_us=guard_us, kind=kind, frames=len(samples),
            predicted_misses=sum(tx.missed for tx, _ in samples),
            observed_misses=sum(actual > tx.frame.deadline_us for tx, actual in samples),
            unexpected_misses=sum(not tx.missed and actual > tx.frame.deadline_us
                                  for tx, actual in samples),
            mean_absolute_error_us=round(sum(errors) / len(errors), 3),
            max_absolute_error_us=max(errors),
        ))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--guard-us", required=True, type=int, help="guard used on the bench")
    parser.add_argument("--horizon-us", type=int, help="same release cutoff as the periodic run")
    args = parser.parse_args(argv)
    try:
        with args.schedule.open(encoding="utf-8-sig", newline="") as source:
            timeline = replay(read_csv(source, args.horizon_us), args.guard_us)
        with args.capture.open(encoding="utf-8-sig", newline="") as stream:
            print(json.dumps(compare(timeline, args.guard_us, stream), indent=2))
    except (ValueError, csv.Error, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
