"""
Automated ingestion of every source dataset into the raw landing zone.

Sources
    churn       Kaggle "Ecommerce Customer Behavior Dataset" (dhairyajeetsingh), REST download
    worldcities Simplemaps Basic World Cities: download page scraped for the current
                (versioned) zip link with BeautifulSoup, robots.txt respected
    worldbank   World Bank API v2 country metadata: current income classification

Landing zone
    data/raw/<file>                       always (local runs, Docker, CI)
    gs://$GCS_BUCKET/raw/<source>/<date>/ also, when GCS_BUCKET is set (cloud runs)

Every run writes data/raw/ingestion_manifest.json (copied to Docs/profiling/) with
the source URL, status, row/column counts, file size, and timestamp per file.

Error handling
    * HTTP retries with exponential backoff on 429/5xx, timeouts on every request
    * downloads are validated (zip integrity, expected columns, row counts) before
      they replace the previous file, and are written atomically
    * if a download fails, the last good file is kept and the run continues
      (status "fallback_existing"); a required source with no file stops the run
    * columns that look like personal data are pseudonymised (salted SHA-256)
      before the file lands - the current sources contain none

Environment
    KAGGLE_DATASET   default dhairyajeetsingh/ecommerce-customer-behavior-dataset
    KAGGLE_USERNAME / KAGGLE_KEY   optional; used only if anonymous download is refused
    SIMPLEMAPS_URL   optional direct zip URL, skips scraping
    GCS_BUCKET, GCP_PROJECT        optional; enables the Cloud Storage upload
    PII_SALT         optional salt for pseudonymisation

Usage
    python Scripts/ingest.py [--sources churn,worldcities,worldbank] [--offline]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_datasets as cd  # noqa: E402  (expected schema and country codes)

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "raw"
PROFILING_DIR = REPO_ROOT / "Docs" / "profiling"

USER_AGENT = "churn-platform-ingest/1.0 (educational data engineering project)"
TIMEOUT = (10, 120)  # connect, read seconds

#file variables (churn_file, worldcities_file, worldbank_file used instead of
# ingested if automated import fails and they already exist from a previous run

KAGGLE_DATASET = "dhairyajeetsingh/ecommerce-customer-behavior-dataset"
KAGGLE_DOWNLOAD = "https://www.kaggle.com/api/v1/datasets/download/{slug}"
CHURN_FILE = "ecommerce_customer_churn_dataset.csv"

SIMPLEMAPS_PAGE = "https://simplemaps.com/data/world-cities"
WORLDCITIES_FILE = "worldcities.csv"
WORLDCITIES_COLUMNS = {"city", "city_ascii", "lat", "lng", "country", "iso2", "iso3",
                       "admin_name", "capital", "population", "id"}

WORLDBANK_API = "https://api.worldbank.org/v2/country/{codes}?format=json&per_page=100"
WORLDBANK_FILE = "wb_country_income.csv"
VALID_INCOME = {"Low income", "Lower middle income", "Upper middle income", "High income"}

# Column names treated as personal data (compared after lower-casing, spaces -> "_").
# Matched on the WHOLE name so measures such as Email_Open_Rate are not caught.
PII_COLUMNS = {"email", "email_address", "phone", "phone_number", "mobile_number",
               "first_name", "last_name", "full_name", "customer_name", "name",
               "address", "street_address", "postal_address", "ssn",
               "social_security_number", "passport_number", "card_number",
               "credit_card_number", "ip_address", "date_of_birth", "dob"}


class IngestError(Exception):
    """A source could not be fetched or failed validation."""


# --------------------------------------------------------------------------
# HTTP and file helpers
# --------------------------------------------------------------------------

def http_session() -> requests.Session:
    """create web client to request data from website"""
    retry = Retry(total=4, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET", "HEAD"), raise_on_status=False)
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    return s


def robots_allows(session: requests.Session, url: str) -> bool:
    """True if robots.txt allows this user agent to fetch url (missing robots.txt = allowed)."""
    parts = urlparse(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        r = session.get(robots_url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise IngestError(f"could not read {robots_url}: {exc}") from exc
    if r.status_code >= 400:
        return True
    rp = RobotFileParser()
    rp.parse(r.text.splitlines())
    return rp.can_fetch(USER_AGENT.split("/")[0], url)


def write_atomic(dest: Path, data: bytes) -> None:
    """Creates a hidden temporary file to write the downloaded data
    and then replaces the temp name with the real name"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)


def extract_csv(zip_bytes: bytes, wanted: str) -> bytes:
    """Return the wanted CSV from a zip, or the only CSV if names differ."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise IngestError("download is not a valid zip file") from exc
    csvs = [n for n in zf.namelist() if n.lower().endswith(".csv")]
    exact = [n for n in csvs if Path(n).name == wanted]
    if exact:
        return zf.read(exact[0])
    if len(csvs) == 1:
        return zf.read(csvs[0])
    raise IngestError(f"zip does not contain {wanted} (found: {csvs})")


def pseudonymise(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Replace columns whose names look like personal data with SHA-256 tokens.
    In our case, there is no PII so nothing ends up being masked """
    salt = os.getenv("PII_SALT", "churn-platform")
    flagged = [c for c in df.columns
               if str(c).strip().lower().replace(" ", "_") in PII_COLUMNS]
    for c in flagged:
        df[c] = df[c].map(lambda v: None if pd.isna(v) else
                          hashlib.sha256(f"{salt}:{v}".encode()).hexdigest()[:16])
    return df, flagged

def validate_csv(data: bytes, required: set[str], min_rows: int, keep_na_text: bool = False
                 ) -> pd.DataFrame:
    """checks that the data was ingested correctly"""
    kw = {"keep_default_na": False, "na_values": [""]} if keep_na_text else {}
    try:
        df = pd.read_csv(io.BytesIO(data), **kw)
    except Exception as exc:  # noqa: BLE001 - any parse failure means a bad download
        raise IngestError(f"file is not a readable CSV: {exc}") from exc
    missing = sorted(required - set(df.columns))
    if missing:
        raise IngestError(f"missing expected columns {missing}")
    if len(df) < min_rows:
        raise IngestError(f"only {len(df)} rows (expected at least {min_rows})")
    return df


# --------------------------------------------------------------------------
# Sources: each returns (dataframe, source_url)
# --------------------------------------------------------------------------
def fetch_churn(session: requests.Session) -> tuple[pd.DataFrame, str]:
    slug = os.getenv("KAGGLE_DATASET", KAGGLE_DATASET)
    url = KAGGLE_DOWNLOAD.format(slug=slug)
    r = session.get(url, timeout=TIMEOUT)
    if r.status_code in (401, 403):
        user, key = os.getenv("KAGGLE_USERNAME"), os.getenv("KAGGLE_KEY")
        if not (user and key):
            raise IngestError(f"Kaggle refused the anonymous download (HTTP {r.status_code}); "
                              "set KAGGLE_USERNAME and KAGGLE_KEY in Docker/.env")
        r = session.get(url, auth=(user, key), timeout=TIMEOUT)
    if r.status_code != 200:
        raise IngestError(f"Kaggle download failed with HTTP {r.status_code}")
    data = extract_csv(r.content, CHURN_FILE)
    return validate_csv(data, set(cd.SOURCE_COLUMNS), min_rows=1000), url


def find_simplemaps_zip(html: str, page_url: str) -> str:
    """Find the Basic (free) world cities zip link on the Simplemaps download page."""
    soup = BeautifulSoup(html, "html.parser")
    links = [urljoin(page_url, a["href"]) for a in soup.find_all("a", href=True)]
    basic = [u for u in links if u.lower().endswith(".zip") and "basic" in u.lower()]
    if not basic:
        raise IngestError("no Basic .zip link found on the Simplemaps page")
    return basic[0]


def fetch_worldcities(session: requests.Session) -> tuple[pd.DataFrame, str]:
    zip_url = os.getenv("SIMPLEMAPS_URL")
    if not zip_url:
        if not robots_allows(session, SIMPLEMAPS_PAGE):
            raise IngestError("robots.txt disallows fetching the Simplemaps page")
        page = session.get(SIMPLEMAPS_PAGE, timeout=TIMEOUT)
        if page.status_code != 200:
            raise IngestError(f"Simplemaps page returned HTTP {page.status_code}")
        zip_url = find_simplemaps_zip(page.text, SIMPLEMAPS_PAGE)
    if not robots_allows(session, zip_url):
        raise IngestError(f"robots.txt disallows {zip_url}")
    r = session.get(zip_url, timeout=TIMEOUT)
    if r.status_code != 200:
        raise IngestError(f"Simplemaps download returned HTTP {r.status_code}")
    data = extract_csv(r.content, WORLDCITIES_FILE)
    # keep_na_text: Namibia's ISO code "NA" must not become a missing value
    return validate_csv(data, WORLDCITIES_COLUMNS, min_rows=1000, keep_na_text=True), zip_url


def parse_worldbank(payload, expected_iso3: set[str]) -> pd.DataFrame:
    """Turn the World Bank API JSON response into one row per country."""
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise IngestError(f"unexpected World Bank response: {str(payload)[:200]}")
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [{
        "iso3": c["id"],
        "iso2": c["iso2Code"],
        "wb_country_name": c["name"],
        "wb_region": (c.get("region") or {}).get("value"),
        "income_group": (c.get("incomeLevel") or {}).get("value"),
        "retrieved_utc": retrieved,
    } for c in payload[1]]
    df = pd.DataFrame(rows)
    missing = expected_iso3 - set(df["iso3"]) if len(df) else expected_iso3
    if missing:
        raise IngestError(f"World Bank response is missing countries {sorted(missing)}")
    bad = df.loc[~df["income_group"].isin(VALID_INCOME), "iso3"].tolist()
    if bad:
        raise IngestError(f"unexpected income group for {bad}")
    no_region = df.loc[df["wb_region"].fillna("").str.strip() == "", "iso3"].tolist()
    if no_region:
        raise IngestError(f"missing World Bank region for {no_region}")

    return df.sort_values("iso3").reset_index(drop=True)


def fetch_worldbank(session: requests.Session) -> tuple[pd.DataFrame, str]:
    codes = sorted(cd.COUNTRY_ISO3.values())
    url = WORLDBANK_API.format(codes=";".join(codes))
    r = session.get(url, timeout=TIMEOUT)
    if r.status_code != 200:
        raise IngestError(f"World Bank API returned HTTP {r.status_code}")
    try:
        payload = r.json()
    except ValueError as exc:
        raise IngestError("World Bank API did not return JSON") from exc
    return parse_worldbank(payload, set(codes)), url


SOURCES = {
    # name: (fetch function, file name, required?)
    "churn": (fetch_churn, CHURN_FILE, True),
    "worldcities": (fetch_worldcities, WORLDCITIES_FILE, False),
    "worldbank": (fetch_worldbank, WORLDBANK_FILE, True),
}


# --------------------------------------------------------------------------
# Cloud Storage
# --------------------------------------------------------------------------
def upload_to_gcs(files: list[tuple[str, Path]], manifest: Path, run_ts: str) -> dict[str, str]:
    """skipped if a local run, but otherwise uploads the file and the run info to bucket
    created by Scripts/gcp/create_cloudsql_instance.sh"""
    bucket_name = os.getenv("GCS_BUCKET")
    if not bucket_name:
        return {}
    from google.cloud import storage  # imported only when uploading

    client = storage.Client(project=os.getenv("GCP_PROJECT") or None)
    bucket = client.bucket(bucket_name)
    day = run_ts[:10]
    uris = {}
    for source, path in files:
        blob = bucket.blob(f"raw/{source}/{day}/{path.name}")
        blob.upload_from_filename(str(path))
        uris[source] = f"gs://{bucket_name}/{blob.name}"
    bucket.blob(f"raw/manifests/{run_ts.replace(':', '')}.json").upload_from_filename(str(manifest))
    return uris


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def describe(path: Path) -> dict:
    df = pd.read_csv(path, keep_default_na=False, na_values=[""])
    return {"rows": int(len(df)), "columns": int(df.shape[1]),
            "bytes": path.stat().st_size}


def run(raw_dir: Path = RAW_DIR, sources: list[str] | None = None, offline: bool = False) -> dict:
    """runs the ingestion steps"""
    raw_dir.mkdir(parents=True, exist_ok=True)
    run_ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    session = http_session()
    entries, failures, landed = [], [], []

    for name in sources or list(SOURCES):
        fetch, filename, required = SOURCES[name]
        dest = raw_dir / filename
        entry = {"source": name, "file": filename, "required": required}
        if offline:
            entry.update(status="offline_existing" if dest.exists() else "missing", url=None)
        else:
            try:
                df, url = fetch(session)
                df, flagged = pseudonymise(df)
                buf = io.StringIO()
                df.to_csv(buf, index=False)
                write_atomic(dest, buf.getvalue().encode("utf-8"))
                entry.update(status="downloaded", url=url, pseudonymised_columns=flagged)
            except (IngestError, requests.RequestException) as exc:
                entry.update(status="fallback_existing" if dest.exists() else "failed",
                             url=None, message=str(exc))
        if dest.exists():
            entry.update(describe(dest))
            landed.append((name, dest))
        elif required:
            failures.append(f"{name}: {entry.get('message', 'no file available')}")
        entry["retrieved_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        entries.append(entry)
        note = f" ({entry['message']})" if entry.get("message") else ""
        print(f"  {name:12s} {entry['status']:18s} {entry.get('rows', 0):>7,} rows{note}")

    manifest = {"run_utc": run_ts, "landing_zone": str(raw_dir.relative_to(REPO_ROOT))
                if raw_dir.is_relative_to(REPO_ROOT) else str(raw_dir), "sources": entries}
    manifest_path = raw_dir / "ingestion_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))

    if not failures:
        uris = upload_to_gcs(landed, manifest_path, run_ts)
        for e in entries:
            if e["source"] in uris:
                e["gcs_uri"] = uris[e["source"]]
                print(f"  uploaded {e['source']} -> {uris[e['source']]}")
        manifest_path.write_text(json.dumps(manifest, indent=2))

    PROFILING_DIR.mkdir(parents=True, exist_ok=True)
    (PROFILING_DIR / "ingestion_manifest.json").write_text(json.dumps(manifest, indent=2))

    if failures:
        raise SystemExit("Required source(s) unavailable:\n  " + "\n  ".join(failures) +
                         f"\nPlace the file(s) in {raw_dir} manually, or fix the cause and rerun.")
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--raw-dir", default=str(RAW_DIR))
    ap.add_argument("--sources", default=",".join(SOURCES),
                    help="comma-separated subset of: " + ", ".join(SOURCES))
    ap.add_argument("--offline", action="store_true",
                    help="skip downloads and use the files already in the raw folder")
    a = ap.parse_args()
    names = [s.strip() for s in a.sources.split(",") if s.strip()]
    unknown = set(names) - set(SOURCES)
    if unknown:
        ap.error(f"unknown source(s): {sorted(unknown)}")
    run(Path(a.raw_dir), names, a.offline)


if __name__ == "__main__":
    main()
