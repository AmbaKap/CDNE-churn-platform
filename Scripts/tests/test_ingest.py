import io
import json
import zipfile

import pandas as pd
import pytest

import clean_datasets as cd
import ingest


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_extract_csv_prefers_named_file_then_single_csv():
    z = make_zip({"readme.txt": b"x", "data/wanted.csv": b"a\n1\n", "other.csv": b"b\n2\n"})
    assert ingest.extract_csv(z, "wanted.csv") == b"a\n1\n"
    z = make_zip({"only.csv": b"c\n3\n"})
    assert ingest.extract_csv(z, "wanted.csv") == b"c\n3\n"
    with pytest.raises(ingest.IngestError):
        ingest.extract_csv(b"not a zip", "wanted.csv")


def test_find_simplemaps_zip_picks_basic_link():
    html = """<a href="/static/data/world-cities/pro/pro_v1.9.zip">Pro</a>
              <a href="/static/data/world-cities/basic/simplemaps_worldcities_basicv1.901.zip">Basic</a>"""
    url = ingest.find_simplemaps_zip(html, ingest.SIMPLEMAPS_PAGE)
    assert url == ("https://simplemaps.com/static/data/world-cities/basic/"
                   "simplemaps_worldcities_basicv1.901.zip")
    with pytest.raises(ingest.IngestError):
        ingest.find_simplemaps_zip("<p>no links</p>", ingest.SIMPLEMAPS_PAGE)


def wb_payload(codes, income="High income"):
    rows = [{"id": c, "iso2Code": c[:2], "name": c, "region": {"value": "R"},
             "incomeLevel": {"value": income}} for c in codes]
    return [{"page": 1, "total": len(rows)}, rows]


def test_parse_worldbank_valid_missing_and_bad_income():
    codes = set(cd.COUNTRY_ISO3.values())
    df = ingest.parse_worldbank(wb_payload(sorted(codes)), codes)
    assert set(df["iso3"]) == codes and (df["income_group"] == "High income").all()
    with pytest.raises(ingest.IngestError, match="missing"):
        ingest.parse_worldbank(wb_payload(sorted(codes)[:-1]), codes)
    with pytest.raises(ingest.IngestError, match="income"):
        ingest.parse_worldbank(wb_payload(sorted(codes), income="Rich"), codes)
    with pytest.raises(ingest.IngestError):
        ingest.parse_worldbank([{"message": [{"value": "error"}]}], codes)


def test_pseudonymise_matches_whole_names_only():
    df = pd.DataFrame({"Email": ["a@x.com"], "Email_Open_Rate": [12.5], "City": ["Paris"]})
    out, flagged = ingest.pseudonymise(df.copy())
    assert flagged == ["Email"]
    assert out.loc[0, "Email"] != "a@x.com" and out.loc[0, "Email_Open_Rate"] == 12.5


class FakeResponse:
    def __init__(self, status=200, text=""):
        self.status_code, self.text = status, text


class FakeSession:
    def __init__(self, robots_status=200, robots_text=""):
        self.r = FakeResponse(robots_status, robots_text)

    def get(self, url, timeout=None):
        return self.r


def test_robots_allows():
    disallow = "User-agent: *\nDisallow: /data/\n"
    assert ingest.robots_allows(FakeSession(200, disallow), "https://x.org/data/a") is False
    assert ingest.robots_allows(FakeSession(200, disallow), "https://x.org/other") is True
    assert ingest.robots_allows(FakeSession(404), "https://x.org/data/a") is True


def fake_sources(monkeypatch, behaviour, tmp_path):
    """behaviour: name -> DataFrame (success) or Exception (failure)."""
    sources = {}
    for name, (_, filename, required) in ingest.SOURCES.items():
        def fetch(session, _name=name):
            result = behaviour[_name]
            if isinstance(result, Exception):
                raise result
            return result.copy(), f"https://example.org/{_name}"
        sources[name] = (fetch, filename, required)
    monkeypatch.setattr(ingest, "SOURCES", sources)
    monkeypatch.setattr(ingest, "PROFILING_DIR", tmp_path / "profiling")
    monkeypatch.delenv("GCS_BUCKET", raising=False)


def test_run_downloads_writes_manifest_and_falls_back(tmp_path, monkeypatch):
    df = pd.DataFrame({"a": [1, 2]})
    fake_sources(monkeypatch, {"churn": df, "worldcities": df, "worldbank": df}, tmp_path)
    m = ingest.run(tmp_path)
    assert {e["status"] for e in m["sources"]} == {"downloaded"}
    assert json.loads((tmp_path / "ingestion_manifest.json").read_text())["sources"][0]["rows"] == 2

    # second run: churn fails, last good file is kept
    fake_sources(monkeypatch, {"churn": ingest.IngestError("down"), "worldcities": df,
                               "worldbank": df}, tmp_path)
    m = ingest.run(tmp_path)
    churn = next(e for e in m["sources"] if e["source"] == "churn")
    assert churn["status"] == "fallback_existing" and churn["rows"] == 2


def test_run_required_source_missing_stops(tmp_path, monkeypatch):
    df = pd.DataFrame({"a": [1]})
    fake_sources(monkeypatch, {"churn": ingest.IngestError("down"), "worldcities":
                               ingest.IngestError("down"), "worldbank": df}, tmp_path)
    with pytest.raises(SystemExit, match="churn"):
        ingest.run(tmp_path)


def test_run_optional_source_missing_continues(tmp_path, monkeypatch):
    df = pd.DataFrame({"a": [1]})
    fake_sources(monkeypatch, {"churn": df, "worldcities": ingest.IngestError("down"),
                               "worldbank": df}, tmp_path)
    m = ingest.run(tmp_path)
    cities = next(e for e in m["sources"] if e["source"] == "worldcities")
    assert cities["status"] == "failed"
