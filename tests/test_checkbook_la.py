import csv
import gzip
import hashlib
import io
import json
import urllib.error
import urllib.parse

import pytest

from auditpulse import cli
from auditpulse.config import Dataset
from auditpulse.source import checkbook_la
from auditpulse.source.checkbook_la import COLUMNS, PRIVATE_COLUMNS, DownloadError, download

UPDATED = "Mon, 28 Dec 2026 18:28:28 GMT"


class FakeResponse(io.BytesIO):
    def __init__(self, content: bytes, updated: str, compress: bool = True):
        super().__init__(gzip.compress(content) if compress else content)
        self.headers = {"X-SODA2-Truth-Last-Modified": updated}
        if compress:
            self.headers["Content-Encoding"] = "gzip"


class FakeSource:
    """Answers like the real source, from a small set of lines per fiscal year."""

    def __init__(self):
        self.years = {
            2018: [("100.10", "Rope"), ("-0.10", "Credit, with a\nline break")],
            2019: [("0.2", "Paint")],
        }
        self.columns = COLUMNS
        self.totals = {
            2018: {"row_count": "2", "total": "100.00"},
            2019: {"row_count": "1", "total": "0.20"},
        }
        self.csv_updated = UPDATED
        self.failures = []
        self.compress = True
        self.urls = []

    def open(self, url):
        self.urls.append(url)
        if self.failures:
            raise self.failures.pop(0)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        assert "department_name='HARBOR'" in query["$where"]
        if ".json?" in url:
            rows = [{"fiscal_year": str(year), **totals} for year, totals in self.totals.items()]
            return FakeResponse(json.dumps(rows).encode(), UPDATED, self.compress)
        year = int(query["$where"].rsplit("=", 1)[1])
        return FakeResponse(self.csv(year), self.csv_updated, self.compress)

    def csv(self, year):
        text = io.StringIO()
        writer = csv.DictWriter(text, self.columns, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for amount, description in self.years[year]:
            writer.writerow(
                {"fiscal_year": year, "dollar_amount": amount, "description": description}
            )
        return text.getvalue().encode()


@pytest.fixture
def source(monkeypatch):
    fake = FakeSource()
    monkeypatch.setattr(checkbook_la, "open_url", fake.open)
    monkeypatch.setattr(checkbook_la.time, "sleep", lambda seconds: None)
    return fake


def names(folder):
    return sorted(path.name for path in folder.iterdir())


@pytest.mark.parametrize("compress", [True, False])
def test_files_are_saved_unchanged_with_a_record(source, tmp_path, compress):
    source.compress = compress

    record = download(tmp_path)

    snapshot = tmp_path / "snapshot"
    assert names(tmp_path) == ["snapshot"]
    assert names(snapshot) == ["payments_2018.csv", "payments_2019.csv", "snapshot.json"]
    assert (snapshot / "payments_2018.csv").read_bytes() == source.csv(2018)
    assert json.loads((snapshot / "snapshot.json").read_text()) == record
    assert (record["row_count"], record["total"]) == (3, "100.20")
    assert record["source_updated_at"] == UPDATED
    assert record["years"][0]["sha256"] == hashlib.sha256(source.csv(2018)).hexdigest()


@pytest.mark.parametrize("wrong", [{"row_count": "3"}, {"total": "100.01"}])
def test_a_year_that_does_not_match_stops_the_download(source, tmp_path, wrong):
    source.totals[2018] |= wrong

    with pytest.raises(DownloadError, match="Fiscal year 2018 does not match"):
        download(tmp_path)

    assert names(tmp_path) == []


def test_private_columns_are_never_requested(source, tmp_path):
    download(tmp_path)

    files = [url for url in source.urls if ".csv?" in url]
    assert len(files) == 2
    for url in files:
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        assert query["$select"].split(",") == list(COLUMNS)
    assert not set(PRIVATE_COLUMNS) & set(COLUMNS)


def test_errors_that_cancel_out_between_years_are_caught(source, tmp_path):
    source.totals[2018]["total"] = "99.00"
    source.totals[2019]["total"] = "1.20"

    with pytest.raises(DownloadError, match="does not match"):
        download(tmp_path)


def test_a_source_that_changes_midway_stops_the_download(source, tmp_path):
    source.csv_updated = "Tue, 29 Dec 2026 18:28:28 GMT"

    with pytest.raises(DownloadError, match="changed during the download"):
        download(tmp_path)


@pytest.mark.parametrize("columns", [COLUMNS + ("new_column",), COLUMNS[::-1]])
def test_changed_columns_stop_the_download(source, tmp_path, columns):
    source.columns = columns

    with pytest.raises(DownloadError, match="columns have changed"):
        download(tmp_path)


def test_lines_without_a_fiscal_year_stop_the_download(source, tmp_path, monkeypatch):
    rows = json.dumps([{"row_count": "1", "total": "5"}]).encode()
    monkeypatch.setattr(checkbook_la, "open_url", lambda url: FakeResponse(rows, UPDATED))

    with pytest.raises(DownloadError, match="without a fiscal year"):
        download(tmp_path)


def test_an_existing_snapshot_is_not_replaced_by_default(source, tmp_path):
    download(tmp_path)
    source.urls.clear()

    with pytest.raises(DownloadError, match="already exists"):
        download(tmp_path)

    assert source.urls == []


def test_refresh_keeps_the_old_snapshot(source, tmp_path):
    first = download(tmp_path)
    source.years[2019] = [("5.00", "Paint")]
    source.totals[2019]["total"] = "5.00"

    second = download(tmp_path, refresh=True)

    old, current = names(tmp_path)[::-1][0], tmp_path / "snapshot"
    assert old.startswith("snapshot-")
    assert json.loads((tmp_path / old / "snapshot.json").read_text()) == first
    assert json.loads((current / "snapshot.json").read_text()) == second
    assert first["sha256"] != second["sha256"]


def test_a_failed_refresh_leaves_the_current_snapshot(source, tmp_path):
    first = download(tmp_path)
    source.totals[2019]["total"] = "9.99"

    with pytest.raises(DownloadError):
        download(tmp_path, refresh=True)

    assert names(tmp_path) == ["snapshot"]
    assert json.loads((tmp_path / "snapshot" / "snapshot.json").read_text()) == first


def http_error(code):
    return urllib.error.HTTPError("https://example.org", code, "failed", None, None)


@pytest.mark.parametrize("error", [http_error(503), http_error(429), TimeoutError(), EOFError()])
def test_temporary_failures_are_retried(source, tmp_path, error):
    source.failures = [error, error]

    assert download(tmp_path)["row_count"] == 3


@pytest.mark.parametrize(("code", "requests"), [(400, 1), (503, 3)])
def test_lasting_failures_stop_the_download(source, tmp_path, code, requests):
    source.failures = [http_error(code)] * 5

    with pytest.raises(DownloadError, match="request to the source failed"):
        download(tmp_path)

    assert len(source.urls) == requests


def test_command_reports_success_then_refuses_to_overwrite(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("auditpulse.config.DATA_DIR", tmp_path)
    monkeypatch.setattr(cli, "PORT", Dataset("port"))

    assert cli.main(["download"]) == 0
    assert "Saved 3 lines worth $100.20." in capsys.readouterr().out
    assert cli.main(["download"]) == 1
    assert "already exists" in capsys.readouterr().err
