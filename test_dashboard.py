import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "example.jsonl"


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "dashboard.py"), *(str(a) for a in args)],
                          capture_output=True, text=True, timeout=6)


class DashboardCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, *rows):
        path = self.dir / "demo.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def test_real_example_aggregation_and_hour_gaps(self):
        result = run("--input", EXAMPLE)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["total"], 6)
        self.assertEqual(report["counts"]["CRITICAL"], 1)
        self.assertEqual(report["counts"]["WARNING"], 1)
        self.assertEqual(report["services"][0]["service"], "demo-api")
        self.assertEqual(report["error_percent"], 33.33)
        hours = report["recent_24_hours"]
        self.assertEqual(len(hours), 24)
        self.assertEqual(hours[-2]["counts"]["ERROR"], 1)
        self.assertEqual(hours[-1]["counts"]["ERROR"], 0)

    def test_time_bounds_normalize_to_utc(self):
        result = run("--input", EXAMPLE, "--since", "2026-11-28T12:00:00+01:00",
                     "--until", "2026-11-28T12:00:00Z")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["total"], 3)

    def test_html_escapes_services_and_omits_messages(self):
        data = self.write({"timestamp": "2027-03-02T03:00:00Z", "level": "ERROR",
                           "service": "<script>test</script>", "message": "hidden-message-123"})
        target = self.dir / "out.html"
        result = run("--input", data, "--html", target, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        rendered = target.read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;test&lt;/script&gt;", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("hidden-message-123", rendered)
        self.assertEqual(json.loads(result.stdout)["total"], 1)

    def test_empty_view(self):
        result = run("--input", EXAMPLE, "--since", "2027-01-01T00:00:00Z")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["recent_24_hours"], [])
        self.assertIsNone(report["observed_from"])

    def test_invalid_input_does_not_leave_html(self):
        data = self.write({"timestamp": "2027-01-01T01:00:00", "service": "lab", "level": "ERROR"})
        target = self.dir / "out.html"
        result = run("--input", data, "--html", target)
        self.assertEqual(result.returncode, 2)
        self.assertIn("input 1, line 1", result.stderr)
        self.assertFalse(target.exists())

    def test_existing_dashboard_not_overwritten(self):
        target = self.dir / "summary.html"
        target.write_text("previous")
        result = run("--input", EXAMPLE, "--html", target)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(target.read_text(), "previous")

    def test_distinct_files_combined(self):
        data = self.write({"timestamp": "2026-11-28T03:00:00Z", "level": "DEBUG", "service": "test"})
        result = run("--input", EXAMPLE, "--input", data)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["total"], 7)
        self.assertEqual(report["counts"]["DEBUG"], 1)
