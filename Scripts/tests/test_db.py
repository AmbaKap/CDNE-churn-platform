import db


def test_split_sql_basic_and_comments():
    sql = """
    -- a comment; with a semicolon
    CREATE TABLE t (a INT);  # another; comment
    /* block; comment */ INSERT INTO t VALUES (1);
    SELECT 'semi;colon' AS s, "dq;" AS d, `odd;name` FROM t;
    """
    stmts = db.split_sql(sql)
    assert len(stmts) == 3
    assert stmts[0].startswith("CREATE TABLE")
    assert stmts[1] == "INSERT INTO t VALUES (1)"
    assert "'semi;colon'" in stmts[2] and "`odd;name`" in stmts[2]


def test_split_sql_escaped_quote_and_no_trailing_semicolon():
    stmts = db.split_sql("SELECT 'it\\'s; fine'; SELECT 2")
    assert stmts == ["SELECT 'it\\'s; fine'", "SELECT 2"]


def test_project_sql_files_split_cleanly():
    root = db.REPO_ROOT / "Scripts" / "sql"
    counts = {p.name: len(db.split_sql(p.read_text())) for p in root.rglob("*.sql")}
    assert counts["oltp_ddl_mysql.sql"] >= 15 + 15     # drops + creates
    assert counts["01_ddl_mysql.sql"] > 10
    assert counts["02_dml_mysql.sql"] > 10
    assert all(n > 0 for n in counts.values())


def test_target_defaults_to_mysql(monkeypatch):
    monkeypatch.delenv("INSTANCE_CONNECTION_NAME", raising=False)
    monkeypatch.delenv("PIPELINE_TARGET", raising=False)
    assert db.target() == "mysql"
    monkeypatch.setenv("INSTANCE_CONNECTION_NAME", "p:r:i")
    assert db.target() == "cloudsql"
