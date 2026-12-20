"""SQLite archive: the single source of truth for everything downloaded.

Every response is kept byte for byte (zlib-compressed, addressed by SHA-256),
together with its URL, status, error and attempt history. Exports are derived
from this database and can always be rebuilt offline.

Request and node identities use the same formulas as the v1 archiver, so a v1
database can be migrated without changing any key.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from andalucia_siel.http import FetchResult

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS payloads(sha256 TEXT PRIMARY KEY, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS responses(
    request_id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    params TEXT NOT NULL,
    election_type INTEGER,
    election INTEGER,
    url TEXT NOT NULL,
    status INTEGER,
    ok INTEGER NOT NULL,
    error TEXT,
    attempts INTEGER NOT NULL,
    fetched_at TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES payloads(sha256),
    headers TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS responses_by_election ON responses(election_type, election, path);
CREATE INDEX IF NOT EXISTS responses_by_ok ON responses(ok);
CREATE TABLE IF NOT EXISTS attempts(
    id INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    status INTEGER,
    sha256 TEXT,
    error TEXT,
    tries INTEGER NOT NULL,
    duration_ms INTEGER
);
CREATE TABLE IF NOT EXISTS nodes(
    node_id TEXT PRIMARY KEY,
    election_type INTEGER NOT NULL,
    election INTEGER NOT NULL,
    level TEXT NOT NULL,
    params TEXT NOT NULL,
    context TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS nodes_by_election ON nodes(election_type, election, level);
CREATE TABLE IF NOT EXISTS failed_branches(
    node_id TEXT PRIMARY KEY,
    election_type INTEGER NOT NULL,
    election INTEGER NOT NULL,
    params TEXT NOT NULL,
    error TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS phases(
    election_type INTEGER NOT NULL,
    election INTEGER NOT NULL,
    phase TEXT NOT NULL,
    done_at TEXT NOT NULL,
    PRIMARY KEY(election_type, election, phase)
);
"""


def canonical(value: Any) -> str:
    """Stable JSON text used for identities and stored parameters."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def request_id(path: str, params: Mapping[str, Any]) -> str:
    return hashlib.sha256(f"{path}?{canonical(dict(params))}".encode()).hexdigest()


def node_id(level: str, params: Mapping[str, Any]) -> str:
    return hashlib.sha256(f"{level}{canonical(dict(params))}".encode()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class StoredResponse:
    request_id: str
    path: str
    params: dict[str, Any]
    election_type: int | None
    election: int | None
    url: str
    status: int | None
    ok: bool
    error: str | None
    attempts: int
    fetched_at: str
    sha256: str
    headers: dict[str, str]

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> StoredResponse:
        return cls(
            request_id=row["request_id"],
            path=row["path"],
            params=json.loads(row["params"]),
            election_type=row["election_type"],
            election=row["election"],
            url=row["url"],
            status=row["status"],
            ok=bool(row["ok"]),
            error=row["error"],
            attempts=row["attempts"],
            fetched_at=row["fetched_at"],
            sha256=row["sha256"],
            headers=json.loads(row["headers"]),
        )


@dataclass(frozen=True)
class Node:
    """A territorial scope: Andalusia, a province, ... down to a polling station."""

    level: str
    params: dict[str, Any]
    context: dict[str, Any]

    @property
    def node_id(self) -> str:
        return node_id(self.level, self.params)


class Store:
    """Thread-safe access to the archive database.

    Each thread gets its own connection; writes are serialised by a lock so
    concurrent workers never see ``database is locked``.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._connections_lock = threading.Lock()
        self._write_lock = threading.Lock()
        with self._write_lock, self._conn() as conn:
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),)
            )
        version = self.meta("schema_version")
        if version != str(SCHEMA_VERSION):
            raise RuntimeError(f"{self.path}: unsupported archive schema version {version}")

    # -- connections -------------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=60, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
            with self._connections_lock:
                self._connections.append(conn)
        return conn

    def close(self) -> None:
        with self._connections_lock:
            for conn in self._connections:
                conn.close()
            self._connections.clear()
        self._local = threading.local()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _write(self, sql: str, args: tuple[Any, ...] = ()) -> None:
        with self._write_lock, self._conn() as conn:
            conn.execute(sql, args)

    # -- metadata ----------------------------------------------------------

    def meta(self, key: str) -> str | None:
        row = self._conn().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        self._write("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, value))

    # -- responses ---------------------------------------------------------

    def get(self, path: str, params: Mapping[str, Any]) -> StoredResponse | None:
        row = (
            self._conn()
            .execute("SELECT * FROM responses WHERE request_id=?", (request_id(path, params),))
            .fetchone()
        )
        return None if row is None else StoredResponse.from_row(row)

    def save(self, result: FetchResult) -> StoredResponse:
        """Record a fetch. A failure never replaces an earlier success."""
        rid = request_id(result.path, result.params)
        digest = hashlib.sha256(result.body).hexdigest()
        compressed = zlib.compress(result.body, 6)  # outside the lock: CPU work
        election_type = result.params.get("tconvocatoria")
        election = result.params.get("fconvocatoria")
        with self._write_lock, self._conn() as conn:
            conn.execute("INSERT OR IGNORE INTO payloads VALUES(?, ?)", (digest, compressed))
            conn.execute(
                "INSERT INTO attempts(request_id, fetched_at, status, sha256, error, tries,"
                " duration_ms) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (
                    rid,
                    result.fetched_at,
                    result.status,
                    digest,
                    result.error,
                    result.attempts,
                    result.duration_ms,
                ),
            )
            previous = conn.execute(
                "SELECT ok, attempts FROM responses WHERE request_id=?", (rid,)
            ).fetchone()
            attempts = result.attempts + (previous["attempts"] if previous else 0)
            if previous and previous["ok"] and not result.ok:
                conn.execute("UPDATE responses SET attempts=? WHERE request_id=?", (attempts, rid))
            else:
                conn.execute(
                    "INSERT OR REPLACE INTO responses VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        result.path,
                        canonical(result.params),
                        election_type,
                        election,
                        result.url,
                        result.status,
                        int(result.ok),
                        result.error,
                        attempts,
                        result.fetched_at,
                        digest,
                        canonical(result.headers),
                    ),
                )
        stored = self.get(result.path, result.params)
        assert stored is not None
        return stored

    def body(self, response: StoredResponse) -> bytes:
        row = (
            self._conn()
            .execute("SELECT body FROM payloads WHERE sha256=?", (response.sha256,))
            .fetchone()
        )
        return zlib.decompress(row["body"]) if row else b""

    def data(self, response: StoredResponse | None) -> Any:
        """Parsed JSON body of a successful response, else ``None``."""
        if response is None or not response.ok:
            return None
        return json.loads(self.body(response))

    def responses(
        self,
        *,
        election_type: int | None = None,
        election: int | None = None,
        failed_only: bool = False,
    ) -> Iterator[StoredResponse]:
        clauses, args = [], []
        if election_type is not None:
            clauses.append("election_type=?")
            args.append(election_type)
        if election is not None:
            clauses.append("election=?")
            args.append(election)
        if failed_only:
            clauses.append("ok=0")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn().execute(f"SELECT * FROM responses{where} ORDER BY path, params", args)
        for row in rows.fetchall():
            yield StoredResponse.from_row(row)

    # -- territorial nodes -------------------------------------------------

    def add_node(self, node: Node) -> None:
        self._write(
            "INSERT INTO nodes VALUES(?, ?, ?, ?, ?, ?) ON CONFLICT(node_id) DO UPDATE"
            " SET context=excluded.context WHERE nodes.context<>excluded.context",
            (
                node.node_id,
                node.params["tconvocatoria"],
                node.params["fconvocatoria"],
                node.level,
                canonical(node.params),
                canonical(node.context),
            ),
        )

    def nodes(self, election_type: int, election: int, level: str) -> list[Node]:
        rows = self._conn().execute(
            "SELECT level, params, context FROM nodes WHERE election_type=? AND election=?"
            " AND level=? ORDER BY params",
            (election_type, election, level),
        )
        return [
            Node(row["level"], json.loads(row["params"]), json.loads(row["context"]))
            for row in rows.fetchall()
        ]

    def elections(self) -> list[tuple[int, int]]:
        """Elections with archived nodes, as ``(election_type, election)``, newest first."""
        rows = self._conn().execute(
            "SELECT DISTINCT election_type, election FROM nodes"
            " ORDER BY election_type DESC, election DESC"
        )
        return [(row[0], row[1]) for row in rows.fetchall()]

    def fail_branch(self, node: Node, error: str) -> None:
        self._write(
            "INSERT OR REPLACE INTO failed_branches VALUES(?, ?, ?, ?, ?, ?)",
            (
                node.node_id,
                node.params["tconvocatoria"],
                node.params["fconvocatoria"],
                canonical(node.params),
                error,
                _now(),
            ),
        )

    def clear_branch(self, node: Node) -> None:
        self._write("DELETE FROM failed_branches WHERE node_id=?", (node.node_id,))

    def failed_branches(self, election_type: int, election: int) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT params, error FROM failed_branches WHERE election_type=? AND election=?"
            " ORDER BY params",
            (election_type, election),
        )
        return [{"params": json.loads(r["params"]), "error": r["error"]} for r in rows.fetchall()]

    # -- crawl checkpoints -------------------------------------------------

    def phase_done(self, election_type: int, election: int, phase: str) -> bool:
        row = (
            self._conn()
            .execute(
                "SELECT 1 FROM phases WHERE election_type=? AND election=? AND phase=?",
                (election_type, election, phase),
            )
            .fetchone()
        )
        return row is not None

    def phases(self, election_type: int, election: int) -> list[str]:
        """Finished crawl phases of an election, e.g. ``core``, ``core:21``, ``parties``."""
        rows = self._conn().execute(
            "SELECT phase FROM phases WHERE election_type=? AND election=? ORDER BY phase",
            (election_type, election),
        )
        return [row[0] for row in rows.fetchall()]

    def mark_phase(self, election_type: int, election: int, phase: str) -> None:
        self._write(
            "INSERT OR REPLACE INTO phases VALUES(?, ?, ?, ?)",
            (election_type, election, phase, _now()),
        )

    def clear_phase(self, election_type: int, election: int, phase: str) -> None:
        self._write(
            "DELETE FROM phases WHERE election_type=? AND election=? AND phase=?",
            (election_type, election, phase),
        )
