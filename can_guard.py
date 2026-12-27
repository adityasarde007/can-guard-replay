"""Offline replay of standard-ID CAN release schedules. No bus interface required."""

import argparse
import csv
import heapq
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, NamedTuple

HEADER = ("release_us", "can_id", "kind", "duration_us", "deadline_us")
KINDS = ("urgent", "routine", "peer")


@dataclass(frozen=True)
class Frame:
    release_us: int
    can_id: int
    kind: str
    duration_us: int
    deadline_us: int

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError("kind must be urgent, routine or peer")
        for name in ("release_us", "can_id", "duration_us", "deadline_us"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} must be an integer")
        if self.release_us < 0:
            raise ValueError("release_us cannot be negative")
        if not 0 <= self.can_id <= 0x7FF:
            raise ValueError("can_id must fit in 11 bits (0x000 to 0x7ff)")
        if self.duration_us <= 0 or self.deadline_us <= 0:
            raise ValueError("duration_us and deadline_us must be positive")


class Transmission(NamedTuple):
    sequence: int
    frame: Frame
    start_us: int

    @property
    def end_us(self):
        return self.start_us + self.frame.duration_us

    @property
    def response_us(self):
        return self.end_us - self.frame.release_us

    @property
    def missed(self):
        return self.response_us > self.frame.deadline_us


def integer(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError(f"expected a nonnegative decimal integer, got {value!r}")
    return int(value)


def read_csv(stream) -> List[Frame]:
    reader = csv.reader(stream, strict=True)
    if tuple(next(reader, [])) != HEADER:
        raise ValueError("expected header: " + ",".join(HEADER))
    frames = []
    for row in reader:
        if not row:
            continue
        try:
            if len(row) != len(HEADER):
                raise ValueError(f"expected {len(HEADER)} columns, got {len(row)}")
            release, ident, kind, duration, deadline = (s.strip() for s in row)
            if not re.fullmatch(r"0[xX][a-fA-F0-9]{1,3}", ident):
                raise ValueError("can_id must be hexadecimal, for example 0x100")
            frames.append(Frame(integer(release), int(ident, 16), kind,
                                integer(duration), integer(deadline)))
        except ValueError as exc:
            raise ValueError(f"line {reader.line_num}: {exc}") from exc
    if not frames:
        raise ValueError("no data rows")
    return frames


def replay(frames: Iterable[Frame], guard_us: int) -> List[Transmission]:
    """Gate local routine starts before known urgent releases; never gate peers."""
    if type(guard_us) is not int or guard_us < 0:
        raise ValueError("guard_us must be a nonnegative integer")
    # Original input order breaks ties between identical releases and IDs.
    events = sorted(enumerate(frames, 1), key=lambda pair: pair[1].release_us)
    if not events:
        raise ValueError("empty schedule")
    owners = {}
    for _, frame in events:
        if owners.setdefault(frame.can_id, frame.kind) != frame.kind:
            raise ValueError(f"0x{frame.can_id:03X} is assigned to multiple kinds")
    now = 0
    pos = 0
    urgent = [f.release_us for _, f in events if f.kind == "urgent"]
    future = 0
    regular, routine = [], []
    timeline = []
    while pos < len(events) or regular or routine:
        if not regular and not routine:
            now = max(now, events[pos][1].release_us)
        while pos < len(events) and events[pos][1].release_us <= now:
            seq, frame = events[pos]
            queue = routine if frame.kind == "routine" else regular
            heapq.heappush(queue, (frame.can_id, frame.release_us, seq, frame))
            pos += 1
        while future < len(urgent) and urgent[future] <= now:
            future += 1
        guarded = future < len(urgent) and urgent[future] - now <= guard_us
        if routine and not guarded and (not regular or routine[0] < regular[0]):
            queue = routine
        elif regular:
            queue = regular
        else:
            # All pending frames are held. A peer may arrive before the urgent one.
            now = events[pos][1].release_us
            continue
        _, _, seq, frame = heapq.heappop(queue)
        tx = Transmission(seq, frame, now)
        timeline.append(tx)
        now = tx.end_us
    return timeline


def summarize(timeline, guard_us):
    """Compute nearest-rank percentiles, splitting urgent, routine and peer traffic."""
    for kind in KINDS:
        group = [tx for tx in timeline if tx.frame.kind == kind]
        if not group:
            continue
        delays = sorted(tx.response_us for tx in group)
        yield dict(guard_us=guard_us, kind=kind, frames=len(group),
                   misses=sum(tx.missed for tx in group),
                   p95_us=delays[(95 * len(group) - 1) // 100],
                   max_us=delays[-1],
                   max_wait_us=max(tx.start_us - tx.frame.release_us for tx in group))


def write_timeline(stream, runs):
    writer = csv.writer(stream)
    writer.writerow(("guard_us", "input_order", *HEADER, "start_us", "end_us",
                     "wait_us", "response_us", "missed"))
    for guard, timeline in runs:
        for tx in timeline:
            f = tx.frame
            writer.writerow((guard, tx.sequence, f.release_us, f"0x{f.can_id:03X}",
                             f.kind, f.duration_us, f.deadline_us, tx.start_us,
                             tx.end_us, tx.start_us - f.release_us,
                             tx.response_us, int(tx.missed)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="CSV of frame release times")
    parser.add_argument("--guards", nargs="+", type=int, default=[0, 540, 1080],
                        metavar="US", help="guard widths in us (default: 0 540 1080)")
    parser.add_argument("--timeline", type=Path, help="write a new per-frame CSV")
    parser.add_argument("--json", action="store_true", help="print summary as JSON")
    args = parser.parse_args(argv)
    if min(args.guards) < 0:
        parser.error("guard widths must be nonnegative")
    try:
        with args.input.open(encoding="utf-8-sig", newline="") as stream:
            frames = read_csv(stream)
        runs = [(g, replay(frames, g)) for g in dict.fromkeys(args.guards)]
        rows = [row for g, ts in runs for row in summarize(ts, g)]
        if args.timeline:
            with args.timeline.open("x", encoding="utf-8", newline="") as stream:
                write_timeline(stream, runs)
    except (ValueError, csv.Error, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        layout = "{:>9}  {:<7}  {:>7}  {:>7}  {:>9}  {:>9}  {:>11}"
        print(layout.format(*rows[0].keys()))
        for row in rows:
            print(layout.format(*row.values()))


if __name__ == "__main__":
    main()
