"""Offline replay of standard-ID CAN release schedules. No bus interface required."""

import argparse
import csv
import heapq
import json
import re
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, List, NamedTuple

__version__ = "0.1.0"
HEADER = ("release_us", "can_id", "kind", "duration_us", "deadline_us")
PERIODIC_HEADER = ("phase_us", "period_us", *HEADER[1:])
MAX_EXPANSION = 1_000_000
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


def read_csv(stream, horizon_us=None) -> List[Frame]:
    """Read one-off releases or expand periodic streams over [0, horizon_us)."""
    reader = csv.reader(stream, strict=True)
    columns = tuple(next(reader, []))
    if columns not in (HEADER, PERIODIC_HEADER):
        raise ValueError("expected header: " + ",".join(HEADER)
                         + " or " + ",".join(PERIODIC_HEADER))
    periodic = columns == PERIODIC_HEADER
    if periodic and (type(horizon_us) is not int or horizon_us <= 0):
        raise ValueError("periodic input requires a positive --horizon-us")
    if not periodic and horizon_us is not None:
        raise ValueError("--horizon-us requires periodic input")

    frames = []
    for row in reader:
        if not row:
            continue
        try:
            if len(row) != len(columns):
                raise ValueError(f"expected {len(columns)} columns, got {len(row)}")
            fields = [s.strip() for s in row]
            ident, kind, duration, deadline = fields[-4:]
            if not re.fullmatch(r"0[xX][a-fA-F0-9]{1,3}", ident):
                raise ValueError("can_id must be hexadecimal, for example 0x100")
            frame = Frame(integer(fields[0]), int(ident, 16), kind,
                          integer(duration), integer(deadline))
            if not periodic:
                frames.append(frame)
                continue
            period = integer(fields[1])
            if not period:
                raise ValueError("period_us must be positive")
            count = max(0, (horizon_us - frame.release_us + period - 1) // period)
            if len(frames) + count > MAX_EXPANSION:
                raise ValueError("over 1,000,000 releases; shorten --horizon-us")
            frames.extend(replace(frame, release_us=t)
                          for t in range(frame.release_us, horizon_us, period))
        except ValueError as exc:
            raise ValueError(f"line {reader.line_num}: {exc}") from exc
    if not frames:
        raise ValueError("no releases in the horizon" if periodic else "no data rows")
    if periodic:
        frames.sort(key=lambda f: f.release_us)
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


def summarize(timeline, guard_us, by_id=False):
    """Group by kind or by numeric CAN ID. Use nearest-rank percentiles."""
    groups = defaultdict(list)
    for tx in timeline:
        groups[tx.frame.can_id if by_id else tx.frame.kind].append(tx)
    for key in sorted(groups) if by_id else KINDS:
        group = groups.get(key)
        if not group:
            continue
        delays = sorted(tx.response_us for tx in group)
        row = dict(guard_us=guard_us, kind=group[0].frame.kind)
        if by_id:
            row["can_id"] = f"0x{key:03X}"
        row.update(frames=len(group), misses=sum(tx.missed for tx in group),
                   p95_us=delays[(95 * len(group) - 1) // 100], max_us=delays[-1],
                   max_wait_us=max(tx.start_us - tx.frame.release_us for tx in group))
        yield row


def timeline_writer(stream):
    writer = csv.writer(stream)
    writer.writerow(("guard_us", "input_order", *HEADER, "start_us", "end_us",
                     "wait_us", "response_us", "missed"))
    return writer


def write_run(writer, guard, timeline):
    for tx in timeline:
        f = tx.frame
        writer.writerow((guard, tx.sequence, f.release_us, f"0x{f.can_id:03X}",
                         f.kind, f.duration_us, f.deadline_us, tx.start_us,
                         tx.end_us, tx.start_us - f.release_us,
                         tx.response_us, int(tx.missed)))


def write_timeline(stream, runs):
    writer = timeline_writer(stream)
    for guard, timeline in runs:
        write_run(writer, guard, timeline)


@contextmanager
def output_files(*paths):
    """Reserve all outputs exclusively. Roll back only files created by this run."""
    with ExitStack() as rollback:
        with ExitStack() as files:
            streams = []
            for path in paths:
                if path is None:
                    streams.append(None)
                    continue
                stream = files.enter_context(path.open("x", encoding="utf-8", newline=""))
                rollback.callback(path.unlink, missing_ok=True)
                streams.append(stream)
            yield streams
        rollback.pop_all()


def print_table(rows):
    names = list(rows[0])
    widths = [max(len(key), max(len(str(r[key])) for r in rows)) for key in names]
    layout = "  ".join("{:" + ("<" if k == "kind" else ">") + str(w) + "}"
                       for k, w in zip(names, widths))
    print(layout.format(*names))
    for row in rows:
        print(layout.format(*(row[key] for key in names)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("input", type=Path, help="CSV of releases or periodic streams")
    parser.add_argument("--guards", nargs="+", type=int, default=[0, 540, 1080],
                        metavar="US", help="guard widths in us (default: 0 540 1080)")
    parser.add_argument("--horizon-us", type=int, help="exclusive release cutoff for periodic CSV")
    parser.add_argument("--by-id", action="store_true", help="summarize each CAN ID separately")
    parser.add_argument("--timeline", type=Path, help="write a new per-frame CSV")
    parser.add_argument("--svg", type=Path, help="draw bus occupancy on a shared time axis")
    parser.add_argument("--json", action="store_true", help="print summary as JSON")
    parser.add_argument("--fail-on-miss", choices=("any", *KINDS),
                        help="exit 1 if the specified traffic misses a deadline in any run")
    args = parser.parse_args(argv)
    guards = list(dict.fromkeys(args.guards))
    if min(guards) < 0:
        parser.error("guard widths must be nonnegative")
    try:
        with args.input.open(encoding="utf-8-sig", newline="") as stream:
            frames = read_csv(stream, args.horizon_us)
        if args.fail_on_miss in KINDS and not any(f.kind == args.fail_on_miss for f in frames):
            parser.error(f"no {args.fail_on_miss} traffic to check")
        if args.svg and len(frames) * len(guards) > 10000:
            parser.error("SVG exceeds 10,000 bars; use --timeline or a smaller run")

        rows, chart_runs = [], []

        with output_files(args.timeline, args.svg) as (csv_out, svg_out):
            writer = timeline_writer(csv_out) if csv_out else None
            for guard in guards:
                timeline = replay(frames, guard)
                rows.extend(summarize(timeline, guard, args.by_id))
                if writer:
                    write_run(writer, guard, timeline)
                if svg_out:
                    chart_runs.append((guard, timeline))
            if svg_out:
                from guard_chart import draw_svg
                svg_out.write(draw_svg(chart_runs))
    except (ValueError, csv.Error, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print_table(rows)
    return int(any(r["misses"] and args.fail_on_miss in ("any", r["kind"]) for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
