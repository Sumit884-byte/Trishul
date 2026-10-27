"""Zetaris evidence for review findings.

Two sources sit behind one saved join in Zetaris:

* ``trishul_history.review_findings``: every finding Trishul reported in an
  earlier review, written to Postgres and registered as a JDBC datasource.
* ``trishul.cwe_weaknesses``: the MITRE CWE catalog, a Lightning REST table.

``trishul.finding_evidence`` joins them on ``cwe_id``. For each finding Trishul
sends one query against that view and returns the SQL and the rows unchanged,
so a reviewer can rerun the query in the Zetaris SQL editor.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from .config import load_env
from .schemas import EvidenceQuery, Finding


EVIDENCE_VIEW = "trishul.finding_evidence"
# What a reviewer reads first comes first: the weakness, then where it was seen.
EVIDENCE_COLUMNS = (
    "cwe_name",
    "likelihood_of_exploit",
    "repository",
    "file",
    "line",
    "reviewed_at",
    "severity",
    "title",
    "cwe_id",
    "review_id",
)
# Each distinct query is one round trip, so a large review stops here.
MAX_QUERIES = 12

# Rule titles from agents.py mapped to the CWE entry they report.
RULE_CWE = {
    "Bare except swallows all errors": 396,
    "Exception handler discards the error": 390,
    "Authorization helper grants access unconditionally": 862,
    "Dynamic code execution via eval": 95,
    "Dynamic code execution via exec": 95,
    "Shell command enabled": 78,
    "Shell command via os.system": 78,
    "Untrusted pickle deserialization": 502,
    "Unsafe YAML loader": 502,
    "Hardcoded credential": 798,
    "SQL query built from formatted input": 89,
    "HTML inserted from a string": 79,
    "Unsanitized HTML injection point": 79,
    "TLS certificate verification disabled": 295,
}
# Model-written findings use their own titles, so fall back to keywords.
KEYWORD_CWE = (
    (re.compile(r"sql injection|sql query built", re.I), 89),
    (re.compile(r"cross[- ]site scripting|\bxss\b|innerhtml", re.I), 79),
    (re.compile(r"command injection|os\.system|shell=true", re.I), 78),
    (re.compile(r"\beval\b|\bexec\b|code injection", re.I), 95),
    (re.compile(r"deserializ|pickle|yaml\.load", re.I), 502),
    (re.compile(r"hard[- ]?coded (credential|secret|password|token)", re.I), 798),
    (re.compile(r"certificate (verification|validation)|verify\s*=\s*false", re.I), 295),
    (re.compile(r"missing authori[sz]ation|grants access", re.I), 862),
)
# The CWE ids the REST table in infra/zetaris/setup/02_cwe.sql requests.
CATALOG_CWE = sorted(set(RULE_CWE.values()) | {cwe for _, cwe in KEYWORD_CWE})


class ZetarisError(Exception):
    pass


def cwe_for(finding: Finding) -> int | None:
    if finding.title in RULE_CWE:
        return RULE_CWE[finding.title]
    text = f"{finding.title} {finding.description}"
    for pattern, cwe in KEYWORD_CWE:
        if pattern.search(text):
            return cwe
    return None


def sql_string(value: str) -> str:
    # Spark SQL string literals use backslash escapes.
    cleaned = " ".join(value.split())
    return "'" + cleaned.replace("\\", "\\\\").replace("'", "\\'") + "'"


def evidence_sql(finding: Finding, limit: int) -> str:
    cwe = cwe_for(finding)
    where = f"cwe_id = {cwe}" if cwe is not None else f"title = {sql_string(finding.title)}"
    return (
        f"SELECT {', '.join(EVIDENCE_COLUMNS)}\n"
        f"FROM {EVIDENCE_VIEW}\n"
        f"WHERE {where}\n"
        "ORDER BY reviewed_at DESC\n"
        f"LIMIT {limit}"
    )


@dataclass(frozen=True)
class EvidenceSettings:
    rest_url: str | None
    org_id: str
    api_key: str | None
    limit: int
    history_dsn: str | None
    username: str | None = None
    password: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.rest_url and (self.api_key or (self.username and self.password)))


def evidence_settings() -> EvidenceSettings:
    load_env()
    try:
        limit = int(os.environ.get("ZETARIS_EVIDENCE_LIMIT", "5"))
    except ValueError:
        limit = 5
    return EvidenceSettings(
        rest_url=os.environ.get("ZETARIS_REST_URL", "").strip().rstrip("/") or None,
        org_id=os.environ.get("ZETARIS_ORG_ID", "1").strip() or "1",
        api_key=os.environ.get("ZETARIS_API_KEY", "").strip() or None,
        limit=min(max(1, limit), 50),
        history_dsn=os.environ.get("TRISHUL_HISTORY_DSN", "").strip() or None,
        username=os.environ.get("ZETARIS_USERNAME", "").strip() or None,
        password=os.environ.get("ZETARIS_PASSWORD", "") or None,
    )


class ZetarisClient:
    """Runs one statement per call against the Zetaris REST API.

    Authenticates with an API key, or with a username and password through
    GET /auth/login, whose idToken is then sent as the bearer token.
    """

    def __init__(
        self,
        rest_url: str,
        org_id: str,
        api_key: str | None = None,
        timeout: float = 60,
        transport: httpx.BaseTransport | None = None,
        username: str | None = None,
        password: str | None = None,
    ):
        self.rest_url = rest_url.rstrip("/")
        self.org_id = org_id
        self.api_key = api_key
        self.timeout = timeout
        self.transport = transport
        self.username = username
        self.password = password
        self._token: str | None = None

    @classmethod
    def from_settings(cls, settings: EvidenceSettings, timeout: float = 60) -> "ZetarisClient":
        return cls(settings.rest_url, settings.org_id, settings.api_key, timeout, username=settings.username, password=settings.password)

    def _headers(self) -> dict[str, str]:
        return {"X-Org-ID": self.org_id, "X-Request-ID": str(uuid.uuid4())}

    def login(self) -> str:
        if not (self.username and self.password):
            raise ZetarisError("Set ZETARIS_API_KEY, or ZETARIS_USERNAME and ZETARIS_PASSWORD")
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                response = client.get(f"{self.rest_url}/auth/login", auth=(self.username, self.password), headers=self._headers())
        except httpx.HTTPError as exc:
            raise ZetarisError(f"Cannot reach {self.rest_url}: {exc}") from exc
        if response.status_code >= 400:
            raise ZetarisError(f"Zetaris login failed ({response.status_code})")
        try:
            token = response.json().get("idToken")
        except (ValueError, AttributeError):
            token = None
        if not isinstance(token, str) or not token:
            raise ZetarisError("Zetaris login did not return an idToken")
        self._token = token
        return token

    def _bearer(self) -> str:
        if self.api_key:
            return self.api_key
        return self._token or self.login()

    def run(self, sql: str, limit: int = 100) -> tuple[list[str], list[list[Any]]]:
        response = self._post(sql, limit)
        if response.status_code in (401, 403) and not self.api_key and self._token:
            # The login token expired; sign in again once.
            self._token = None
            response = self._post(sql, limit)
        if response.status_code in (401, 403):
            credential = "API key" if self.api_key else "login token"
            raise ZetarisError(f"Zetaris rejected the {credential} ({response.status_code})")
        return self._parse(response)

    def _post(self, sql: str, limit: int) -> httpx.Response:
        # Zetaris rejects a trailing semicolon.
        statement = sql.strip().rstrip(";").strip()
        headers = {"Authorization": f"Bearer {self._bearer()}", **self._headers()}
        body = {"queryId": str(uuid.uuid4()), "sql": statement, "source": "SqlEditor", "limit": limit}
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                return client.post(f"{self.rest_url}/sql-editor/sqls/run", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ZetarisError(f"Cannot reach {self.rest_url}: {exc}") from exc

    def _parse(self, response: httpx.Response) -> tuple[list[str], list[list[Any]]]:
        if response.status_code >= 400:
            raise ZetarisError(f"Zetaris returned HTTP {response.status_code}: {_message(response)}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ZetarisError("Zetaris returned a response that is not JSON") from exc
        if not isinstance(payload, dict):
            raise ZetarisError("Zetaris returned an unexpected response shape")
        names, data = payload.get("headers") or [], payload.get("data") or []
        if not isinstance(names, list) or not isinstance(data, list) or not all(isinstance(row, list) for row in data):
            raise ZetarisError("Zetaris returned an unexpected response shape")
        columns = [str(item.get("name", "")) if isinstance(item, dict) else str(item) for item in names]
        return columns, data


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict):
        for key in ("msg", "message", "error"):
            if isinstance(body.get(key), str):
                return body[key].split("\n", 1)[0][:200]
    return str(body)[:200]


class HistoryStore:
    """Writes reported findings to the Postgres table Zetaris reads as a source."""

    def __init__(self, dsn: str, connect: Callable[[str], Any] | None = None):
        self.dsn = dsn
        self.connect = connect

    def record(self, review_id: str, repository: str, source: str, findings: list[Finding]) -> int:
        if not findings:
            return 0
        connect = self.connect or _psycopg_connect
        reviewed_at = datetime.now(timezone.utc)
        rows = [
            (review_id, reviewed_at, repository, source, item.file, item.line, item.severity, item.category, item.title, item.agent, cwe_for(item))
            for item in findings
        ]
        with connect(self.dsn) as connection:
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO review_findings "
                    "(review_id, reviewed_at, repository, source, file, line, severity, category, title, agent, cwe_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    rows,
                )
            connection.commit()
        return len(rows)


def _psycopg_connect(dsn: str):
    try:
        import psycopg
    except ImportError as exc:
        raise ZetarisError("TRISHUL_HISTORY_DSN is set but psycopg is not installed") from exc
    return psycopg.connect(dsn, connect_timeout=5)


class EvidenceService:
    def __init__(self, client: ZetarisClient, limit: int = 5, history: HistoryStore | None = None):
        self.client = client
        self.limit = limit
        self.history = history

    @classmethod
    def from_env(cls) -> "EvidenceService | None":
        settings = evidence_settings()
        if not settings.configured:
            return None
        client = ZetarisClient.from_settings(settings)
        history = HistoryStore(settings.history_dsn) if settings.history_dsn else None
        return cls(client, settings.limit, history)

    def query(self, finding: Finding) -> EvidenceQuery:
        sql = evidence_sql(finding, self.limit)
        cwe = cwe_for(finding)
        try:
            columns, rows = self.client.run(sql, self.limit)
        except ZetarisError as exc:
            return EvidenceQuery(sql=sql, cwe_id=cwe, error=str(exc))
        return EvidenceQuery(sql=sql, cwe_id=cwe, columns=columns, rows=rows)

    def attach(self, findings: list[Finding]) -> tuple[list[Finding], list[str]]:
        """Return the findings with evidence attached, plus any errors to report."""
        cache: dict[str, EvidenceQuery] = {}
        attached = []
        for finding in findings:
            sql = evidence_sql(finding, self.limit)
            if sql not in cache and len(cache) >= MAX_QUERIES:
                attached.append(finding)
                continue
            if sql not in cache:
                cache[sql] = self.query(finding)
            attached.append(finding.model_copy(update={"evidence_query": cache[sql]}))
        errors = sorted({f"Zetaris evidence: {item.error}" for item in cache.values() if item.error})
        return attached, errors

    def record(self, repository: str, source: str, findings: list[Finding]) -> list[str]:
        if self.history is None:
            return []
        try:
            self.history.record(str(uuid.uuid4()), repository, source, findings)
        except Exception as exc:  # A failed write must not fail the review.
            return [f"Review history: {exc}"]
        return []
