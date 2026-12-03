"""
SQLite-backed long-term memory store.

Everything personal the assistant learns lives here: facts, preferences,
habits, episodic summaries and a rolling log of tool usage (the raw signal
habits are mined from). SQLite is used because it gives us ACID writes,
FTS5 full-text search and zero extra dependencies - the whole thing is one
file the user can back up or delete.

The store is deliberately dumb: it does CRUD, deduplication, ranking data
access and simple aggregates. All LLM work (extraction/reflection) and
scoring live in engine.py / extractor.py.
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from array import array
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

_KINDS = {"fact", "preference", "habit", "episode", "task", "note"}


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def normalize_text(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"[^\w\s\u0600-\u06FF]", "", text)
    return text.strip()


def dedupe_key(kind: str, text: str) -> str:
    return hashlib.sha1(f"{kind}|{normalize_text(text)}".encode("utf-8")).hexdigest()


def pack_vector(vector) -> bytes:
    return array("f", [float(x) for x in vector]).tobytes()


def unpack_vector(blob) -> list:
    if not blob:
        return []
    values = array("f")
    values.frombytes(blob)
    return list(values)


def cosine(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0 or norm_b <= 0:
        return 0.0
    return dot / ((norm_a ** 0.5) * (norm_b ** 0.5))


def _row_to_dict(row) -> dict:
    if row is None:
        return {}
    data = dict(row)
    for field in ("meta",):
        if field in data and isinstance(data[field], str):
            try:
                data[field] = json.loads(data[field])
            except Exception:
                data[field] = {}
    return data


class MemoryStore:
    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.RLock()
        self.fts = False
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._check_integrity()
        self._init_schema()

    # ── connection / schema ──────────────────────────────────

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    @contextmanager
    def _db(self):
        """Connection + transaction that is always closed afterwards."""
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _check_integrity(self):
        """If the database file is corrupt, move it aside instead of failing
        every future memory operation."""
        if not os.path.exists(self.path):
            return
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            result = conn.execute("PRAGMA quick_check").fetchone()[0]
            if result != "ok":
                raise sqlite3.DatabaseError(result)
        except sqlite3.DatabaseError as exc:
            corrupt = f"{self.path}.corrupt-{int(time.time())}"
            print(f"[memory] Database is corrupt ({exc}); moving it to {corrupt} and starting fresh.")
            try:
                os.replace(self.path, corrupt)
            except OSError:
                pass
        finally:
            conn.close()

    def _init_schema(self):
        with self._lock, self._db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    text TEXT NOT NULL,
                    context TEXT DEFAULT '',
                    subject TEXT DEFAULT 'user',
                    importance REAL DEFAULT 0.5,
                    confidence REAL DEFAULT 0.5,
                    evidence INTEGER DEFAULT 1,
                    source TEXT DEFAULT '',
                    project TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    last_accessed REAL DEFAULT 0,
                    access_count INTEGER DEFAULT 0,
                    dedupe TEXT UNIQUE,
                    meta TEXT DEFAULT '{}',
                    vec BLOB,
                    vec_model TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_memories_kind ON memories(kind);
                CREATE INDEX IF NOT EXISTS idx_memories_seen ON memories(last_seen);

                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pattern TEXT NOT NULL,
                    trigger TEXT DEFAULT '',
                    action TEXT DEFAULT '',
                    pattern_key TEXT UNIQUE,
                    confidence REAL DEFAULT 0.5,
                    evidence INTEGER DEFAULT 1,
                    source TEXT DEFAULT '',
                    first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    meta TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    kind TEXT NOT NULL,
                    name TEXT DEFAULT '',
                    detail TEXT DEFAULT '',
                    project TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
                CREATE INDEX IF NOT EXISTS idx_events_name ON events(name);

                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT DEFAULT '',
                    started_at REAL,
                    ended_at REAL,
                    summary TEXT NOT NULL,
                    importance REAL DEFAULT 0.5,
                    created_at REAL NOT NULL,
                    vec BLOB,
                    vec_model TEXT
                );

                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                """
            )

            try:
                conn.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                        text, context,
                        content='memories', content_rowid='id',
                        tokenize='unicode61 remove_diacritics 2'
                    );

                    CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                        INSERT INTO memories_fts(rowid, text, context)
                        VALUES (new.id, new.text, new.context);
                    END;

                    CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, text, context)
                        VALUES ('delete', old.id, old.text, old.context);
                    END;

                    CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF text, context ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts, rowid, text, context)
                        VALUES ('delete', old.id, old.text, old.context);
                        INSERT INTO memories_fts(rowid, text, context)
                        VALUES (new.id, new.text, new.context);
                    END;
                    """
                )
                self.fts = True
            except sqlite3.OperationalError as exc:
                print(f"[memory] FTS5 unavailable ({exc}); falling back to LIKE search.")
                self.fts = False

            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    # ── memories ─────────────────────────────────────────────

    def add_memory(
        self,
        kind: str,
        text: str,
        *,
        context: str = "",
        importance: float = 0.55,
        confidence: float = 0.6,
        source: str = "",
        project: str = "",
        vector=None,
        vector_model: str = "",
        meta: dict = None,
    ):
        """Insert, or merge into an existing identical memory.

        Returns (memory_id, created: bool).
        """
        kind = kind if kind in _KINDS else "fact"
        text = (text or "").strip()
        if len(text) < 3:
            return None, False

        now = time.time()
        key = dedupe_key(kind, text)
        importance = max(0.0, min(1.0, float(importance)))
        confidence = max(0.0, min(1.0, float(confidence)))
        meta_json = json.dumps(meta or {}, ensure_ascii=False)
        blob = pack_vector(vector) if vector else None

        with self._lock, self._db() as conn:
            existing = conn.execute(
                "SELECT id, text, importance, confidence FROM memories WHERE dedupe = ?", (key,)
            ).fetchone()

            if existing:
                new_text = text if len(text) > len(existing["text"]) else existing["text"]
                conn.execute(
                    """
                    UPDATE memories SET
                        text = ?, importance = MAX(importance, ?), confidence = MAX(confidence, ?),
                        evidence = evidence + 1, updated_at = ?, last_seen = ?,
                        vec = COALESCE(?, vec), vec_model = COALESCE(?, vec_model),
                        source = CASE WHEN ? = '' THEN source ELSE ? END
                    WHERE id = ?
                    """,
                    (new_text, importance, confidence, now, now, blob, vector_model or None,
                     source, source, existing["id"]),
                )
                return existing["id"], False

            cursor = conn.execute(
                """
                INSERT INTO memories
                    (kind, text, context, importance, confidence, evidence, source, project,
                     created_at, updated_at, last_seen, dedupe, meta, vec, vec_model)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (kind, text, context, importance, confidence, source, project,
                 now, now, now, key, meta_json, blob, vector_model or None),
            )
            return cursor.lastrowid, True

    def merge_into(self, memory_id: int, text: str = "", importance: float = None,
                   confidence: float = None):
        now = time.time()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT text, importance, confidence FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if not row:
                return False
            new_text = text if text and len(text) > len(row["text"]) else row["text"]
            conn.execute(
                """
                UPDATE memories SET text = ?, importance = MAX(importance, ?),
                    confidence = MAX(confidence, ?), evidence = evidence + 1,
                    updated_at = ?, last_seen = ?
                WHERE id = ?
                """,
                (new_text, importance if importance is not None else row["importance"],
                 confidence if confidence is not None else row["confidence"], now, now, memory_id),
            )
            return True

    def get_memory(self, memory_id: int) -> dict:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
            return _row_to_dict(row)

    def list_memories(self, kind: str = None, limit: int = 100, offset: int = 0) -> list:
        query = "SELECT * FROM memories"
        params = []
        if kind:
            query += " WHERE kind = ?"
            params.append(kind)
        query += " ORDER BY importance DESC, updated_at DESC LIMIT ? OFFSET ?"
        params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
        with self._db() as conn:
            rows = conn.execute(query, params).fetchall()
            return [_row_to_dict(row) for row in rows]

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock, self._db() as conn:
            cursor = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cursor.rowcount > 0

    def all_for_scoring(self, limit: int = 5000) -> list:
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT id, kind, text, context, importance, confidence, created_at,
                       updated_at, last_seen, access_count, vec, vec_model
                FROM memories ORDER BY updated_at DESC LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
            results = []
            for row in rows:
                data = dict(row)
                data["vec"] = unpack_vector(data.get("vec"))
                results.append(data)
            return results

    def find_similar(self, vector, model: str, kind: str = None, threshold: float = 0.9, limit: int = 3) -> list:
        """Brute-force cosine search over stored vectors of the same model."""
        if not vector:
            return []
        query = "SELECT id, text, kind, importance, confidence, vec FROM memories WHERE vec IS NOT NULL AND vec_model = ?"
        params = [model]
        if kind:
            query += " AND kind = ?"
            params.append(kind)
        matches = []
        with self._db() as conn:
            for row in conn.execute(query, params):
                score = cosine(vector, unpack_vector(row["vec"]))
                if score >= threshold:
                    matches.append({
                        "id": row["id"], "text": row["text"], "kind": row["kind"],
                        "importance": row["importance"], "confidence": row["confidence"],
                        "similarity": score,
                    })
        matches.sort(key=lambda item: item["similarity"], reverse=True)
        return matches[:limit]

    def touch(self, memory_ids) -> None:
        memory_ids = [int(mid) for mid in memory_ids if mid]
        if not memory_ids:
            return
        now = time.time()
        with self._lock, self._db() as conn:
            conn.executemany(
                "UPDATE memories SET last_accessed = ?, access_count = access_count + 1 WHERE id = ?",
                [(now, mid) for mid in memory_ids],
            )

    def backup(self, max_age_hours: int = 24) -> bool:
        """Keeps one rolling .bak copy, at most once per max_age_hours."""
        try:
            last = float(self.get_meta("last_backup_at") or 0)
        except (TypeError, ValueError):
            last = 0.0
        if time.time() - last < max_age_hours * 3600:
            return False

        source = None
        target = None
        try:
            source = self._connect()
            target = sqlite3.connect(self.path + ".bak")
            source.backup(target)
            self.set_meta("last_backup_at", time.time())
            return True
        except Exception as exc:
            print(f"[memory] Backup failed: {exc}")
            return False
        finally:
            if target is not None:
                target.close()
            if source is not None:
                source.close()

    def set_vector(self, memory_id: int, vector, model: str) -> None:
        with self._lock, self._db() as conn:
            conn.execute(
                "UPDATE memories SET vec = ?, vec_model = ? WHERE id = ?",
                (pack_vector(vector) if vector else None, model or None, memory_id),
            )

    def search_fts(self, query: str, limit: int = 50) -> list:
        """Returns [(id, score)] with higher score = better. Empty on no match."""
        words = [w for w in re.findall(r"[\w\u0600-\u06FF]+", query or "") if len(w) > 1]
        if not words:
            return []
        with self._db() as conn:
            if self.fts:
                expression = " OR ".join('"' + w.replace('"', '""') + '"' for w in words[:12])
                try:
                    rows = conn.execute(
                        "SELECT rowid, bm25(memories_fts) AS rank FROM memories_fts "
                        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                        (expression, limit),
                    ).fetchall()
                    return [(row["rowid"], -float(row["rank"])) for row in rows]
                except sqlite3.OperationalError:
                    pass
            like = f"%{query.strip()}%"
            rows = conn.execute(
                "SELECT id FROM memories WHERE text LIKE ? OR context LIKE ? LIMIT ?",
                (like, like, limit),
            ).fetchall()
            return [(row["id"], 1.0) for row in rows]

    # ── habits ───────────────────────────────────────────────

    @staticmethod
    def habit_key(pattern: str, trigger: str) -> str:
        return hashlib.sha1(
            f"{normalize_text(pattern)}|{normalize_text(trigger)}".encode("utf-8")
        ).hexdigest()

    def upsert_habit(self, pattern: str, trigger: str, action: str,
                     confidence: float = 0.5, evidence: int = 1,
                     source: str = "", increment: bool = False, meta: dict = None) -> int:
        pattern = (pattern or "").strip()
        trigger = (trigger or "").strip()
        if not pattern:
            return None

        now = time.time()
        key = self.habit_key(pattern, trigger)
        confidence = max(0.0, min(1.0, float(confidence)))
        evidence = max(1, int(evidence))
        meta_json = json.dumps(meta or {}, ensure_ascii=False)

        with self._lock, self._db() as conn:
            existing = conn.execute(
                "SELECT id, evidence, confidence, action FROM habits WHERE pattern_key = ?", (key,)
            ).fetchone()
            if existing:
                if increment:
                    new_evidence = existing["evidence"] + evidence
                else:
                    new_evidence = max(existing["evidence"], evidence)
                new_action = action if len(action or "") > len(existing["action"] or "") else existing["action"]
                conn.execute(
                    """
                    UPDATE habits SET evidence = ?, confidence = MAX(confidence, ?),
                        action = ?, last_seen = ?, source = CASE WHEN ? = '' THEN source ELSE ? END,
                        meta = ?
                    WHERE id = ?
                    """,
                    (new_evidence, confidence, new_action, now, source, source, meta_json, existing["id"]),
                )
                return existing["id"]

            cursor = conn.execute(
                """
                INSERT INTO habits (pattern, trigger, action, pattern_key, confidence,
                                    evidence, source, first_seen, last_seen, meta)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pattern, trigger, action, key, confidence, evidence, source, now, now, meta_json),
            )
            return cursor.lastrowid

    def list_habits(self, min_confidence: float = 0.0, active_days: int = 120, limit: int = 40) -> list:
        cutoff = time.time() - active_days * 86400
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT * FROM habits
                WHERE confidence >= ? AND last_seen >= ?
                ORDER BY confidence DESC, evidence DESC LIMIT ?
                """,
                (float(min_confidence), cutoff, int(limit)),
            ).fetchall()
            return [_row_to_dict(row) for row in rows]

    def delete_habit(self, habit_id: int) -> bool:
        with self._lock, self._db() as conn:
            return conn.execute("DELETE FROM habits WHERE id = ?", (habit_id,)).rowcount > 0

    # ── events (habit signal) ────────────────────────────────

    def add_event(self, kind: str, name: str = "", detail: str = "", project: str = "") -> None:
        with self._lock, self._db() as conn:
            conn.execute(
                "INSERT INTO events (ts, kind, name, detail, project) VALUES (?, ?, ?, ?, ?)",
                (time.time(), kind, name, detail[:500], project),
            )

    def tool_frequency(self, days: int = 90, min_count: int = 3) -> list:
        """Aggregates repeated tool usage by (tool, 3-hour bucket, weekday/weekend)."""
        cutoff = time.time() - max(1, days) * 86400
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT
                    name,
                    CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER) / 3 AS bucket,
                    (CAST(strftime('%w', ts, 'unixepoch', 'localtime') AS INTEGER) IN (0, 6)) AS weekend,
                    COUNT(*) AS count,
                    COUNT(DISTINCT date(ts, 'unixepoch', 'localtime')) AS days_seen,
                    MAX(ts) AS last_ts
                FROM events
                WHERE kind = 'tool' AND ts >= ? AND name != ''
                GROUP BY name, bucket, weekend
                HAVING count >= ?
                ORDER BY count DESC
                """,
                (cutoff, int(min_count)),
            ).fetchall()
            return [dict(row) for row in rows]

    def prune_events(self, days: int = 180) -> int:
        cutoff = time.time() - max(1, days) * 86400
        with self._lock, self._db() as conn:
            return conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,)).rowcount

    # ── episodes ─────────────────────────────────────────────

    def add_episode(self, summary: str, *, project: str = "", started_at: float = None,
                    ended_at: float = None, importance: float = 0.5,
                    vector=None, vector_model: str = "") -> int:
        with self._lock, self._db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO episodes (project, started_at, ended_at, summary, importance,
                                      created_at, vec, vec_model)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (project, started_at or time.time(), ended_at or time.time(),
                 summary.strip(), importance, time.time(),
                 pack_vector(vector) if vector else None, vector_model or None),
            )
            return cursor.lastrowid

    def delete_episode(self, episode_id: int) -> bool:
        with self._lock, self._db() as conn:
            return conn.execute("DELETE FROM episodes WHERE id = ?", (episode_id,)).rowcount > 0

    def recent_episodes(self, limit: int = 3) -> list:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id, project, started_at, ended_at, summary, importance, created_at "
                "FROM episodes ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(row) for row in rows]

    # ── meta / stats / export ────────────────────────────────

    def set_meta(self, key: str, value) -> None:
        with self._lock, self._db() as conn:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value),
            )

    def get_meta(self, key: str, default=None):
        with self._db() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        raw = row["value"]
        try:
            return json.loads(raw)
        except Exception:
            return raw

    def stats(self) -> dict:
        with self._db() as conn:
            by_kind = {
                row["kind"]: row["count"]
                for row in conn.execute("SELECT kind, COUNT(*) AS count FROM memories GROUP BY kind")
            }
            habits = conn.execute("SELECT COUNT(*) FROM habits").fetchone()[0]
            episodes = conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            last_episode = conn.execute("SELECT MAX(created_at) FROM episodes").fetchone()[0]
        try:
            size = sum(
                os.path.getsize(self.path + suffix)
                for suffix in ("", "-wal", "-shm")
                if os.path.exists(self.path + suffix)
            )
        except OSError:
            size = 0
        return {
            "memories": sum(by_kind.values()),
            "by_kind": by_kind,
            "habits": habits,
            "episodes": episodes,
            "events": events,
            "last_episode_at": last_episode,
            "last_consolidated_at": self.get_meta("last_consolidated_at"),
            "db_path": self.path,
            "db_bytes": size,
            "fts": self.fts,
        }

    def export(self) -> dict:
        with self._db() as conn:
            memories = [
                {k: row[k] for k in row.keys() if k not in ("vec", "vec_model")}
                for row in conn.execute("SELECT * FROM memories ORDER BY id")
            ]
            habits = [dict(row) for row in conn.execute("SELECT * FROM habits ORDER BY id")]
            episodes = [
                {k: row[k] for k in row.keys() if k not in ("vec", "vec_model")}
                for row in conn.execute("SELECT * FROM episodes ORDER BY id")
            ]
        return {
            "exported_at": time.time(),
            "memories": memories,
            "habits": habits,
            "episodes": episodes,
        }

    def wipe(self, kind: str = None) -> int:
        """Deletes memories (optionally one kind), plus habits/episodes when
        wiping everything. Events are cleared only on a full wipe."""
        with self._lock, self._db() as conn:
            if kind:
                return conn.execute("DELETE FROM memories WHERE kind = ?", (kind,)).rowcount
            removed = conn.execute("DELETE FROM memories").rowcount
            conn.execute("DELETE FROM habits")
            conn.execute("DELETE FROM episodes")
            conn.execute("DELETE FROM events")
            return removed
