"""Regression cases plus a small, intentionally slow reference implementation."""
import contextlib
import csv
import io
import json
from pathlib import Path
import random
import tempfile
import unittest

from can_guard import Frame, HEADER, main, read_csv, replay, summarize

DEMO = Path(__file__).with_name("example.csv")


def reference(frames, guard):
    """Scan each idle microsecond without an event queue."""
    left = list(enumerate(frames, 1))
    now, result = 0, []
    while left:
        blocked = any(f.kind == "urgent" and now < f.release_us <= now + guard
                      for f in frames)
        ready = [(f.can_id, f.release_us, n, f) for n, f in left
                 if f.release_us <= now and not (blocked and f.kind == "routine")]
        if not ready:
            now += 1
            continue
        _, _, seq, chosen = min(ready)
        result.append((seq, now))
        left.remove((seq, chosen))
        now += chosen.duration_us
    return result


class Timing(unittest.TestCase):
    def test_simultaneous_contention(self):
        jobs = [Frame(0, ident, "peer", 10, 30) for ident in (0x7FF, 0, 7)]
        self.assertEqual([tx.sequence for tx in replay(jobs, 0)], [2, 3, 1])

    def test_nonpreemption_and_deadline_equality(self):
        jobs = [Frame(0, 10, "routine", 9, 9), Frame(1, 1, "urgent", 2, 10)]
        low, high = replay(jobs, 0)
        self.assertEqual(high.start_us, 9)
        self.assertEqual(high.response_us, 10)
        self.assertFalse(high.missed or low.missed)

    def test_guard_left_edge_and_expiry(self):
        jobs = [Frame(80, 10, "routine", 30, 50), Frame(100, 1, "urgent", 4, 9)]
        self.assertTrue(replay(jobs, 19)[1].missed)
        a, b = replay(jobs, 20)
        self.assertEqual((a.start_us, b.start_us), (100, 104))
        self.assertFalse(a.missed)
        self.assertTrue(b.missed)

    def test_peer_can_fill_a_guarded_gap(self):
        jobs = [Frame(0, 20, "routine", 5, 80), Frame(4, 9, "peer", 10, 10),
                Frame(6, 1, "urgent", 2, 4)]
        result = replay(jobs, 9)
        self.assertEqual([(x.sequence, x.start_us) for x in result],
                         [(2, 4), (3, 14), (1, 16)])
        self.assertTrue(result[1].missed)

    def test_same_identifier_fifo(self):
        jobs = [Frame(t, 8, "routine", 4, 30) for t in (5, 0, 0, 1)]
        self.assertEqual([x.sequence for x in replay(jobs, 100)], [2, 3, 4, 1])

    def test_class_does_not_override_id(self):
        jobs = [Frame(2, 10, "urgent", 5, 10), Frame(2, 1, "peer", 5, 10)]
        self.assertEqual(replay(jobs, 10)[0].frame.kind, "peer")

    def test_invalid_schedules(self):
        for args in [(-1, 1, "peer", 1, 1), (0, 0x800, "peer", 1, 1),
                     (0, 1, "other", 1, 1), (0, 1, "peer", 0, 1),
                     (0, 1, "peer", 1, -1), (1.2, 1, "peer", 1, 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Frame(*args)
        with self.assertRaises(ValueError):
            replay([], 0)
        with self.assertRaises(ValueError):
            replay([Frame(1, 0, "peer", 2, 1)], -1)
        with self.assertRaises(ValueError):
            replay([Frame(0, 1, kind, 2, 1) for kind in ("urgent", "peer")], 0)

    def test_percentile_and_misses(self):
        jobs = [Frame(0, 1, "peer", 10, 150) for _ in range(20)]
        row, = summarize(replay(jobs, 0), 0)
        self.assertEqual((row["p95_us"], row["max_us"], row["misses"]), (190, 200, 5))

    def test_randomized_against_reference(self):
        rng = random.Random(17)
        for trial in range(250):
            jobs = []
            for _ in range(rng.randint(1, 22)):
                ident = rng.randrange(9)
                kind = ("peer", "urgent", "routine")[ident % 3]
                jobs.append(Frame(rng.randrange(40), ident, kind, rng.randint(1, 9), 10))
            guard = rng.randrange(20)
            actual = [(tx.sequence, tx.start_us) for tx in replay(jobs, guard)]
            self.assertEqual(actual, reference(jobs, guard), f"trial {trial}")


class Files(unittest.TestCase):
    def test_bad_inputs(self):
        header = ",".join(HEADER) + "\n"
        for line in ["", "0,0x100,urgent,10", "0,100,urgent,10,15",
                     "0,0xFFF,urgent,10,15", "0,0x1,peer,5.5,9", "x,0x1,peer,5,9"]:
            with self.subTest(row=line), self.assertRaises(ValueError):
                read_csv(io.StringIO(header + line))
        with self.assertRaisesRegex(ValueError, "header"):
            read_csv(io.StringIO("wrong header"))

    def test_example_cli_and_timeline(self):
        with tempfile.TemporaryDirectory() as folder, io.StringIO() as output:
            path = Path(folder) / "out.csv"
            with contextlib.redirect_stdout(output):
                main([str(DEMO), "--timeline", str(path), "--json"])
            rows = json.loads(output.getvalue())
            self.assertEqual([(x["guard_us"], x["misses"]) for x in rows
                              if x["kind"] == "urgent"], [(0, 3), (540, 1), (1080, 1)])
            self.assertEqual([x["misses"] for x in rows if x["kind"] == "routine"],
                             [0, 2, 3])
            with path.open(newline="") as stream:
                events = list(csv.DictReader(stream))
            self.assertEqual(len(events), 30)
            self.assertEqual(events[1]["response_us"], "880")

    def test_protect_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "keep.csv"
            path.write_text("keep")
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main([str(DEMO), "--timeline", str(path)])
            self.assertEqual(path.read_text(), "keep")

    def test_large_idle_gap(self):
        rows = "release_us,can_id,kind,duration_us,deadline_us\n1000000000000,0x1,peer,5,8"
        self.assertEqual(replay(read_csv(io.StringIO(rows)), 0)[0].response_us, 5)


if __name__ == "__main__":
    unittest.main()
