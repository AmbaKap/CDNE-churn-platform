"""
Database helpers shared by the pipeline steps.

Connection modes (chosen from environment variables):
    Cloud SQL   INSTANCE_CONNECTION_NAME=PROJECT:REGION:INSTANCE
                Connects with the Cloud SQL Python Connector using Application
                Default Credentials - no Auth Proxy needed.
    Socket      DB_UNIX_SOCKET=/cloudsql/PROJECT:REGION:INSTANCE (Cloud Run)
    Host/port   DB_HOST / DB_PORT (local Docker MySQL, or any reachable MySQL)

Always required: DB_USER, DB_PASSWORD.
Optional: DB_SSL_CA (path to server-ca.pem for SSL over a public IP).

A Docker/.env file is read if present; real environment variables win.
"""
from __future__ import annotations

import atexit
import os
from pathlib import Path

import pandas as pd
import pymysql

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / "Docker" / ".env"

_connector = None  # Cloud SQL connector, created on first use


def load_dotenv(path: Path = ENV_FILE) -> None:
    """Minimal .env reader (KEY=VALUE lines); never overrides existing variables."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def require_env(*names: str) -> None:
    missing = [n for n in names if not os.getenv(n)]
    if missing:
        raise SystemExit(f"Missing environment variable(s): {', '.join(missing)} "
                         "(see Docker/.env.example)")


def target() -> str:
    """'cloudsql' when an instance connection name is configured, else 'mysql'."""
    if os.getenv("INSTANCE_CONNECTION_NAME"):
        return "cloudsql"
    if os.getenv("PIPELINE_TARGET") == "cloudsql":
        raise SystemExit("INSTANCE_CONNECTION_NAME is not set - run "
                         "Scripts/gcp/create_cloudsql_instance.sh first (README, Option B)")
    return "mysql"


def connect(database: str | None = None):
    """Open a PyMySQL connection (autocommit off) for the configured target."""
    require_env("DB_USER", "DB_PASSWORD")
    user, password = os.environ["DB_USER"], os.environ["DB_PASSWORD"]

    if target() == "cloudsql":
        global _connector
        from google.cloud.sql.connector import Connector  # imported only in cloud mode

        if _connector is None:
            _connector = Connector()
            atexit.register(_connector.close)
        # extra keyword arguments are passed through to pymysql.Connection
        kwargs = {"user": user, "password": password, "charset": "utf8mb4", "autocommit": False}
        if database:
            kwargs["database"] = database
        return _connector.connect(os.environ["INSTANCE_CONNECTION_NAME"], "pymysql", **kwargs)

    kw = dict(user=user, password=password, charset="utf8mb4",
              autocommit=False, connect_timeout=30)
    if os.getenv("DB_UNIX_SOCKET"):
        kw["unix_socket"] = os.environ["DB_UNIX_SOCKET"]
    else:
        kw["host"] = os.getenv("DB_HOST", "127.0.0.1")
        kw["port"] = int(os.getenv("DB_PORT", "3306"))
    if os.getenv("DB_SSL_CA"):
        kw["ssl"] = {"ca": os.environ["DB_SSL_CA"]}
    if database:
        kw["database"] = database
    return pymysql.connect(**kw)


def split_sql(text: str) -> list[str]:
    """Split a SQL script on ';' while ignoring semicolons in quotes and comments."""
    stmts, buf, i, n = [], [], 0, len(text)
    quote = None
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if quote:
            buf.append(ch)
            if ch == "\\" and quote != "`":
                buf.append(nxt)
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
        elif (ch == "-" and nxt == "-") or ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        elif ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def run_sql_file(conn, path: Path, pre: list[tuple[str, tuple]] | None = None) -> None:
    """Execute every statement in a SQL file; print any SELECT results; commit at the end."""
    stmts = split_sql(path.read_text(encoding="utf-8"))
    print(f"  {path.name}: {len(stmts)} statements")
    with conn.cursor() as cur:
        for sql, params in pre or []:
            cur.execute(sql, params)
        for k, stmt in enumerate(stmts, 1):
            try:
                cur.execute(stmt)
            except pymysql.MySQLError as exc:
                conn.rollback()
                head = " ".join(stmt.split())[:160]
                raise RuntimeError(f"{path.name} statement {k} failed: {exc}\n  -> {head}") from exc
            if cur.description:
                cols = [d[0] for d in cur.description]
                print(pd.DataFrame(cur.fetchall(), columns=cols).to_string(index=False))
    conn.commit()
