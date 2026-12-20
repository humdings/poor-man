"""load_deflators falls back to the committed GDP and CPI when FRED does not respond."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "series.json"
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_data


def committed():
    return json.loads(DATA.read_text(encoding="utf-8"))["deflators"]


def live_rows(record, since=None):
    rows = [(date.fromisoformat(day), value) for day, value in record["points"]]
    if since is not None:
        rows = [row for row in rows if row[0] >= since]
    return rows


def fred_stub(series):
    """A fred_csv stand-in. A series id mapped to None behaves like an HTTP 403."""

    def fake(series_id):
        return series.get(series_id)

    return fake


def run(series):
    out = io.StringIO()
    with (
        mock.patch.object(fetch_data, "fred_csv", side_effect=fred_stub(series)),
        contextlib.redirect_stdout(out),
    ):
        result = fetch_data.load_deflators()
    return result, out.getvalue()


class DeflatorFallbackTests(unittest.TestCase):
    def test_fred_success_uses_live_series(self):
        saved = committed()
        cpi_sa = live_rows(saved["cpi"], date(1947, 1, 1))
        nsa = live_rows(saved["cpi"])
        result, log = run({"GDP": live_rows(saved["gdp"]), "CPIAUCSL": cpi_sa, "CPIAUCNS": nsa})
        self.assertEqual(result, saved)
        self.assertNotIn("committed", log)

    def test_fred_403_falls_back_to_committed_deflators(self):
        saved = committed()
        result, log = run({"GDP": None, "CPIAUCSL": None, "CPIAUCNS": None})
        self.assertEqual(result["gdp"]["points"], saved["gdp"]["points"])
        self.assertEqual(result["cpi"]["points"], saved["cpi"]["points"])
        self.assertEqual(result["cpi"]["start"], "1913-01-01")
        self.assertEqual(result["cpi"]["history_fred_id"], "CPIAUCNS")
        self.assertIn("Using the committed GDP deflator", log)
        self.assertIn("Using the committed CPIAUCSL deflator", log)
        # Records stay as a live FRED build writes them, so a later live refresh
        # does not churn the snapshot's retrieval text.
        self.assertEqual(result, saved)

    def test_only_gdp_missing_keeps_live_cpi(self):
        saved = committed()
        cpi_sa = live_rows(saved["cpi"], date(1947, 1, 1))
        result, _ = run({"GDP": None, "CPIAUCSL": cpi_sa, "CPIAUCNS": live_rows(saved["cpi"])})
        self.assertEqual(result["gdp"]["points"], saved["gdp"]["points"])
        self.assertEqual(result["cpi"], saved["cpi"])

    def test_missing_cpiaucns_keeps_committed_history_before_1947(self):
        saved = committed()
        cpi_sa = live_rows(saved["cpi"], date(1947, 1, 1))
        result, log = run({"GDP": live_rows(saved["gdp"]), "CPIAUCSL": cpi_sa, "CPIAUCNS": None})
        self.assertEqual(result["cpi"]["points"], saved["cpi"]["points"])
        self.assertEqual(result["cpi"]["history_fred_id"], "CPIAUCNS")
        self.assertIn("committed CPI before", log)

    def test_fred_403_without_committed_deflators_still_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "series.json"
            with mock.patch.object(fetch_data, "OUT", missing), self.assertRaises(SystemExit):
                run({"GDP": None, "CPIAUCSL": None, "CPIAUCNS": None})


if __name__ == "__main__":
    unittest.main()
