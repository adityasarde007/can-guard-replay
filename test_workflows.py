"""Tests of CSV expansion, visual reports, deadline checks and external traces."""
import contextlib
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import can_guard as cg
from compare_capture import CAPTURE_HEADER, compare, main as compare_main
from guard_chart import axis, draw_svg

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "example.csv"
ECU = ROOT / "powertrain.csv"
PERIODIC = ",".join(cg.PERIODIC_HEADER) + "\n"
CAPTURE = ",".join(CAPTURE_HEADER) + "\n"


def run_cli(*args):
    with contextlib.redirect_stdout(io.StringIO()) as stream:
        code = cg.main([str(arg) for arg in args] + ["--json"])
    return code, json.loads(stream.getvalue())


class Streams(unittest.TestCase):
    def test_expansion_cutoff_and_stable_order(self):
        s = PERIODIC + "1,3,0x30,peer,2,4\n0,4,0x10,urgent,2,4\n"
        frames = cg.read_csv(io.StringIO(s), 7)
        self.assertEqual([(f.release_us, f.can_id) for f in frames],
                         [(0, 16), (1, 48), (4, 48), (4, 16)])
        self.assertEqual(cg.replay(frames, 0)[-1].end_us, 8)

    def test_bad_period_or_empty_horizon(self):
        for period, horizon in [(0, 100), (1, 5), (10, 0), (10, None), (1, 1_000_006)]:
            with self.subTest(period=period, horizon=horizon), self.assertRaises(ValueError):
                cg.read_csv(io.StringIO(PERIODIC + f"5,{period},0x1,peer,1,5"), horizon)

    def test_no_silent_truncation_of_release_csv(self):
        with DEMO.open() as stream, self.assertRaisesRegex(ValueError, "periodic input"):
            cg.read_csv(stream, 1000)

    def test_periodic_equivalent_to_explicit(self):
        s = PERIODIC + "0,6,0x2,routine,3,5\n1,4,0x1,urgent,2,4\n"
        auto = cg.read_csv(io.StringIO(s), 12)
        manual = [cg.Frame(0, 2, "routine", 3, 5), cg.Frame(1, 1, "urgent", 2, 4),
                  cg.Frame(5, 1, "urgent", 2, 4), cg.Frame(6, 2, "routine", 3, 5),
                  cg.Frame(9, 1, "urgent", 2, 4)]
        for guard in range(6):
            self.assertEqual(cg.replay(auto, guard), cg.replay(manual, guard))

    def test_documented_powertrain_result(self):
        code, rows = run_cli(ECU, "--horizon-us", 30000)
        self.assertEqual(code, 0)
        self.assertEqual([r["misses"] for r in rows if r["kind"] == "urgent"], [6, 2, 2])
        self.assertEqual([r["max_wait_us"] for r in rows if r["kind"] == "routine"],
                         [0, 1010, 1010])
        self.assertEqual(sum(r["frames"] for r in rows), 60)

    def test_per_id_and_duplicate_guards(self):
        _, rows = run_cli(ECU, "--horizon-us", 30000, "--guards", 540, 540, "--by-id")
        self.assertEqual([r["can_id"] for r in rows],
                         ["0x100", "0x280", "0x300", "0x500", "0x600"])
        self.assertEqual(sum(r["frames"] for r in rows), 20)

    def test_exit_codes(self):
        for kind, expected in (("routine", 0), ("peer", 0), ("urgent", 1), ("any", 1)):
            code, rows = run_cli(DEMO, "--guards", 0, "--fail-on-miss", kind)
            self.assertEqual(code, expected)
            self.assertEqual(len(rows), 3)

    def test_absent_class_cannot_pass(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "only_peer.csv"
            path.write_text(",".join(cg.HEADER) + "\n0,0x8,peer,4,5")
            with self.assertRaises(SystemExit) as exc, contextlib.redirect_stderr(io.StringIO()):
                run_cli(path, "--fail-on-miss", "urgent")
            self.assertEqual(exc.exception.code, 2)


class Reports(unittest.TestCase):
    def test_exact_readme_graphic(self):
        with DEMO.open() as stream:
            frames = cg.read_csv(stream)
        svg = draw_svg([(g, cg.replay(frames, g)) for g in (0, 540, 1080)])
        self.assertEqual(svg, (ROOT / "example.svg").read_text(encoding="utf-8"))
        root = ET.fromstring(svg)
        self.assertEqual(len(root.findall(".//{*}g/{*}title")), 30)
        self.assertIn("4 late / 10", svg)

    def test_axis_handles_single_microsecond(self):
        for span in (1, 3, 10, 11, 97, 998, 9981, 10**13):
            step, ticks = axis(span)
            self.assertGreaterEqual(step * ticks, span)
            self.assertLessEqual(ticks, 10)
            self.assertLess(step * (ticks - 1), span)

    def test_nonzero_time_origin(self):
        tx = cg.replay([cg.Frame(10**13, 7, "peer", 1, 1)], 0)
        self.assertIn('width="880.00000"', draw_svg([(0, tx)]))

    def test_cli_writes_both(self):
        with tempfile.TemporaryDirectory() as d:
            csv_path = Path(d) / "run.csv"
            svg_path = Path(d) / "run.svg"
            run_cli(DEMO, "--timeline", csv_path, "--svg", svg_path)
            self.assertEqual(len(csv_path.read_text().splitlines()), 31)
            self.assertEqual(ET.parse(svg_path).getroot().attrib["role"], "img")

    def test_output_collision_rolls_back(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fresh.csv"
            other = Path(d) / "existing.svg"
            other.write_text("keep")
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                run_cli(DEMO, "--timeline", path, "--svg", other)
            self.assertFalse(path.exists())
            self.assertEqual(other.read_text(), "keep")

    def test_oversized_chart_does_not_leave_files(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "chart.svg"
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                run_cli(ECU, "--horizon-us", 6000000, "--svg", path)
            self.assertFalse(path.exists())


class Captures(unittest.TestCase):
    def setUp(self):
        self.jobs = [cg.Frame(0, 2, "routine", 4, 6), cg.Frame(1, 1, "urgent", 2, 2)]
        self.tx = cg.replay(self.jobs, 2)
        self.data = "2,2,0x001,3\n2,1,0x002,6\n"

    def test_match_by_release_identity_and_exact_deadline(self):
        urgent, routine = compare(self.tx, 2, io.StringIO(CAPTURE + self.data))
        self.assertEqual(urgent["unexpected_misses"], 1)
        self.assertEqual(routine["predicted_misses"], 1)
        self.assertEqual(routine["observed_misses"], 0)
        self.assertEqual(routine["mean_absolute_error_us"], 1)

    def test_refuse_incomplete_or_mismatched_data(self):
        for log in ("", "2,1,0x002,7\n", self.data * 2, self.data.replace("0x001", "0x002"),
                    self.data.replace("2,2,", "3,2,"), self.data.replace(",6", ",0"),
                    self.data.replace("2,1,", "2,3,"), "1,0,2,3,4"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                compare(self.tx, 2, io.StringIO(CAPTURE + log))

    def test_cli_capture(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            capture = Path(d) / "trace.csv"
            schedule = Path(d) / "schedule.csv"
            schedule.write_text(",".join(cg.HEADER) + "\n0,0x2,routine,4,6\n1,0x1,urgent,2,2\n")
            capture.write_text(CAPTURE + self.data)
            compare_main([str(schedule), str(capture), "--guard-us", "2"])
            self.assertEqual(json.loads(out.getvalue())[0]["observed_misses"], 1)


if __name__ == "__main__":
    unittest.main()
