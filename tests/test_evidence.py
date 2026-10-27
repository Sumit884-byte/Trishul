import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from apps.api.trishul.evidence import (
    CATALOG_CWE,
    EvidenceService,
    HistoryStore,
    ZetarisClient,
    cwe_for,
    evidence_sql,
)
from apps.api.trishul.main import app
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.schemas import Finding
from scripts.zetaris_setup import SETUP, fill, split_statements
from tests.conftest import git, init_repo


def _finding(title: str, **extra) -> Finding:
    values = {
        "severity": "high",
        "category": "security",
        "file": "app.py",
        "line": 3,
        "title": title,
        "description": "",
        "evidence": "Added line 3",
        "confidence": 0.9,
    }
    values.update(extra)
    return Finding(**values)


class Zetaris:
    """Records each request and answers like the Zetaris SQL editor API."""

    def __init__(self, rows=None, status=200):
        self.requests = []
        self.rows = rows if rows is not None else [["r-1", "2026-10-20 10:00:00", "shop", "db.py", 12, "high", "SQL query built from formatted input", 89, "SQL Injection", "High"]]
        self.status = status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"msg": "denied"})
        return httpx.Response(200, json={"engine": "lightning", "headers": [{"name": "review_id"}, {"name": "reviewed_at"}], "data": self.rows})

    def client(self) -> ZetarisClient:
        return ZetarisClient("http://zetaris.test/api/v1.0", "7", "key-1", transport=httpx.MockTransport(self.handler))


def test_rule_titles_and_model_titles_map_to_cwe_entries():
    assert cwe_for(_finding("SQL query built from formatted input")) == 89
    assert cwe_for(_finding("Possible SQL injection in report filter")) == 89
    assert cwe_for(_finding("Mutable default argument", category="bug")) is None
    assert {89, 79, 78, 95, 295, 390, 396, 502, 798, 862} == set(CATALOG_CWE)


def test_setup_sql_requests_every_mapped_cwe_entry():
    text = fill((SETUP / "02_cwe.sql").read_text())
    ids = text.split("/cwe/weakness/", 1)[1].split('"', 1)[0]
    assert sorted(int(item) for item in ids.split(",")) == CATALOG_CWE


def test_evidence_sql_filters_by_cwe_or_by_an_escaped_title():
    assert "WHERE cwe_id = 89" in evidence_sql(_finding("SQL query built from formatted input"), 5)
    sql = evidence_sql(_finding("Don't ship\\it\n now", category="bug"), 3)
    assert "WHERE title = 'Don\\'t ship\\\\it now'" in sql
    assert sql.endswith("LIMIT 3")
    assert "FROM trishul.finding_evidence" in sql


def test_client_sends_the_zetaris_headers_and_reads_rows():
    zetaris = Zetaris()
    columns, rows = zetaris.client().run("SELECT 1;", 5)
    request = zetaris.requests[0]
    assert request.url == "http://zetaris.test/api/v1.0/sql-editor/sqls/run"
    assert request.headers["Authorization"] == "Bearer key-1"
    assert request.headers["X-Org-ID"] == "7"
    assert request.headers["X-Request-ID"]
    body = json.loads(request.content)
    assert body["sql"] == "SELECT 1"
    assert body["limit"] == 5 and body["source"] == "SqlEditor"
    assert columns == ["review_id", "reviewed_at"]
    assert rows[0][0] == "r-1"


def test_rejected_key_is_reported_on_the_finding_not_raised():
    service = EvidenceService(Zetaris(status=401).client())
    evidence = service.query(_finding("Hardcoded credential"))
    assert evidence.error == "Zetaris rejected the API key (401)"
    assert evidence.cwe_id == 798
    assert evidence.rows == []


def test_attach_runs_one_query_per_distinct_finding():
    zetaris = Zetaris()
    service = EvidenceService(zetaris.client(), limit=5)
    findings = [
        _finding("SQL query built from formatted input"),
        _finding("SQL query built from formatted input", line=9),
        _finding("Mutable default argument", category="bug"),
    ]
    attached, errors = service.attach(findings)
    assert errors == []
    assert len(zetaris.requests) == 2
    assert attached[0].evidence_query.rows == attached[1].evidence_query.rows
    assert attached[0].evidence_query.sql.startswith("SELECT cwe_name, likelihood_of_exploit")
    assert attached[2].evidence_query.cwe_id is None


class Cursor:
    def __init__(self, sink):
        self.sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def executemany(self, sql, rows):
        self.sink.extend(rows)


class Connection(Cursor):
    def cursor(self):
        return Cursor(self.sink)

    def commit(self):
        pass


def test_history_store_writes_one_row_per_finding_with_its_cwe():
    rows = []
    store = HistoryStore("postgresql://test", connect=lambda dsn: Connection(rows))
    written = store.record("r-2", "shop", "staged", [_finding("Unsafe YAML loader"), _finding("Mutable default argument", category="bug")])
    assert written == 2
    assert rows[0][0] == "r-2" and rows[0][2] == "shop" and rows[0][-1] == 502
    assert rows[1][-1] is None


def test_review_attaches_evidence_and_records_history_afterwards(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "db.py").write_text('def find(cursor, name):\n    cursor.execute(f"SELECT * FROM users WHERE name = {name}")\n')
    git(repo, "add", "db.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")
    zetaris, written = Zetaris(), []
    store = HistoryStore("postgresql://test", connect=lambda dsn: Connection(written))
    service = EvidenceService(zetaris.client(), history=store)
    result = asyncio.run(ReviewOrchestrator(evidence=service).review(str(repo), "staged"))
    sql_finding = next(item for item in result.findings if item.title == "SQL query built from formatted input")
    assert sql_finding.evidence_query.cwe_id == 89
    assert sql_finding.evidence_query.rows[0][2] == "shop"
    assert len(written) == len(result.findings)
    assert result.status == "completed"


def test_failed_history_write_is_reported_but_does_not_fail_the_review(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "app.py").write_text("import yaml\nconfig = yaml.load(open('c.yml'))\n")
    git(repo, "add", "app.py")
    monkeypatch.setenv("TRISHUL_ALLOWED_ROOT", str(tmp_path))
    monkeypatch.setenv("TRISHUL_LLM_PROVIDER", "mock")

    def refuse(dsn):
        raise OSError("connection refused")

    service = EvidenceService(Zetaris().client(), history=HistoryStore("postgresql://test", connect=refuse))
    result = asyncio.run(ReviewOrchestrator(evidence=service).review(str(repo), "staged"))
    assert result.findings
    assert "Review history: connection refused" in result.errors
    assert result.status == "completed"


def test_evidence_endpoint_needs_zetaris_settings():
    client = TestClient(app)
    assert client.get("/api/evidence/status").json() == {"zetaris": False, "history": False}
    response = client.post("/api/evidence", json=_finding("Hardcoded credential").model_dump())
    assert response.status_code == 400


def test_setup_statements_split_outside_quotes_and_fill_placeholders(monkeypatch):
    statements = split_statements("-- note; here\nCREATE X DESCRIBE BY \"a;b\";\nSELECT ';' FROM t;\n")
    assert statements == ['CREATE X DESCRIBE BY "a;b"', "SELECT ';' FROM t"]
    monkeypatch.setenv("TRISHUL_HISTORY_PASSWORD", "pw")
    assert fill('password "{{TRISHUL_HISTORY_PASSWORD}}"') == 'password "pw"'
    assert fill('"{{TRISHUL_HISTORY_JDBC_URL}}"') == '"jdbc:postgresql://trishul-history:5432/trishul"'


class LoginZetaris:
    """Answers /auth/login with Basic auth and accepts only the token it issued."""

    def __init__(self):
        self.logins = 0
        self.token = "token-1"
        self.requests = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/auth/login"):
            if request.headers.get("Authorization", "").startswith("Basic ") and request.headers.get("X-Org-ID") == "1":
                self.logins += 1
                self.token = f"token-{self.logins}"
                return httpx.Response(200, json={"idToken": self.token, "refreshToken": "r"})
            return httpx.Response(401)
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        return httpx.Response(200, json={"headers": ["one"], "data": [["1"]]})

    def client(self, password="pw") -> ZetarisClient:
        return ZetarisClient("http://zetaris.test/api/v1.0", "1", transport=httpx.MockTransport(self.handler), username="admin@zetaris.com", password=password)


def test_username_and_password_log_in_and_send_the_id_token():
    zetaris = LoginZetaris()
    client = zetaris.client()
    assert client.run("SELECT 1", 1) == (["one"], [["1"]])
    assert client.run("SELECT 1", 1) == (["one"], [["1"]])
    assert zetaris.logins == 1


def test_an_expired_login_token_signs_in_again_once():
    zetaris = LoginZetaris()
    client = zetaris.client()
    client.run("SELECT 1", 1)
    zetaris.token = "rotated"
    assert client.run("SELECT 1", 1) == (["one"], [["1"]])
    assert zetaris.logins == 2


def test_failed_login_is_reported_on_the_finding():
    zetaris = LoginZetaris()

    def refuse(request):
        return httpx.Response(401) if request.url.path.endswith("/auth/login") else zetaris.handler(request)

    client = ZetarisClient("http://zetaris.test/api/v1.0", "1", transport=httpx.MockTransport(refuse), username="a", password="wrong")
    evidence = EvidenceService(client).query(_finding("Hardcoded credential"))
    assert evidence.error == "Zetaris login failed (401)"


def test_username_and_password_count_as_configured(monkeypatch):
    from apps.api.trishul.evidence import evidence_settings

    monkeypatch.setenv("ZETARIS_REST_URL", "http://zetaris.test/api/v1.0")
    assert not evidence_settings().configured
    monkeypatch.setenv("ZETARIS_USERNAME", "admin@zetaris.com")
    monkeypatch.setenv("ZETARIS_PASSWORD", "pw")
    assert evidence_settings().configured
