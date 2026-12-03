"""
MemoryEngine - the orchestrator that makes the pieces feel like one memory.

Responsibilities:
  * remember / recall / forget (the model-facing API)
  * hybrid retrieval: semantic vectors + FTS5 + character trigrams + recency
  * session context: the compact "what I know" block injected at connect
  * passive learning: buffer conversation turns, consolidate them in the
    background into facts, preferences, habits and an episode summary
  * habit mining from the tool-usage event log
  * maintenance: prune old events, backfill embeddings, surface profile items

Never let memory failures break the voice loop: every public method is
defensive and the hooks are wrapped in try/except.
"""

import asyncio
import json
import os
import re
import time
from collections import defaultdict
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is in requirements.txt
    load_dotenv = None

from plugins.base import lazy_singleton

from .embedder import EmbeddingEngine
from .extractor import Extractor, heuristic_extract
from .notes import NoteStore
from .store import MemoryStore, cosine, normalize_text

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_DB = _BACKEND_DIR / "memory_store" / "memory.db"

# The memory plugin can be exercised before server.py has loaded the .env
# (tests, standalone scripts), so load it here too. Existing values win.
if load_dotenv:
    load_dotenv(_BACKEND_DIR / ".env", override=False)

_TOOL_EVENT_SKIP = {
    "recall", "remember", "forget_memory", "list_memories", "memory_stats",
    "list_habits", "record_habit", "read_plugin_guide",
}
_SENSITIVE_KEYS = re.compile(r"pass|secret|token|key|credential|auth", re.IGNORECASE)

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "what", "when", "where", "who",
    "how", "does", "did", "was", "were", "user", "users", "his", "her", "their",
    "they", "them", "from", "have", "has", "had", "not", "but", "you", "your",
    "can", "will", "would", "could", "should", "about", "into", "over", "under",
    "just", "very", "really", "some", "any", "all", "one", "two", "are", "is",
    "tell", "know", "remember", "please", "thing", "things",
}


def _content_tokens(text: str) -> set:
    return {
        word for word in normalize_text(text).split()
        if len(word) >= 3 and word not in _STOPWORDS
    }

_BUCKETS = [
    "late night", "early morning", "morning", "late morning",
    "midday", "afternoon", "evening", "night",
]

_PERIOD_PHRASES = {
    "late night": "late at night",
    "early morning": "in the early morning",
    "morning": "in the morning",
    "late morning": "in the late morning",
    "midday": "at midday",
    "afternoon": "in the afternoon",
    "evening": "in the evening",
    "night": "at night",
}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def trigram_similarity(a: str, b: str) -> float:
    """Dice coefficient over character trigrams - cheap offline fuzzy match."""
    a = normalize_text(a)
    b = normalize_text(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    a = f"  {a}  "
    b = f"  {b}  "
    grams_a = {a[i:i + 3] for i in range(len(a) - 2)}
    grams_b = {b[i:i + 3] for i in range(len(b) - 2)}
    if not grams_a or not grams_b:
        return 0.0
    return 2 * len(grams_a & grams_b) / (len(grams_a) + len(grams_b))


def _recency(ts: float, now: float, half_life_days: float = 60.0) -> float:
    if not ts:
        return 0.0
    age_days = max(0.0, (now - ts) / 86400)
    return 0.5 ** (age_days / half_life_days)


class MemoryEngine:
    def __init__(self, store: MemoryStore = None, embedder: EmbeddingEngine = None,
                 extractor: Extractor = None, notes: NoteStore = None,
                 db_path: str = None):
        self.store = store or MemoryStore(db_path or os.getenv("MEMORY_DB_PATH") or str(_DEFAULT_DB))
        self.embedder = embedder or EmbeddingEngine()
        self.extractor = extractor or Extractor()
        self.notes = notes or NoteStore(str(_BACKEND_DIR / "memory_notes"))

        self._buffers = defaultdict(list)
        self._buffer_started = {}
        self._tasks = {}
        self._locks = {}
        self._startup_task = None

    # ── public memory API ────────────────────────────────────

    async def embed_texts(self, texts):
        return await asyncio.to_thread(self.embedder.embed, texts)

    async def remember(self, kind: str, text: str, *, context: str = "",
                       importance: float = 0.55, confidence: float = 0.6,
                       source: str = "conversation", project: str = "") -> dict:
        text = (text or "").strip()
        if len(text) < 3:
            return {"success": False, "message": "That's too short to remember."}

        vectors, model = await self.embed_texts([text])
        vector = vectors[0] if vectors else None

        # Semantic dedupe: near-identical text in the same kind is the same memory.
        if vector:
            similar = await asyncio.to_thread(
                self.store.find_similar, vector, model, kind, 0.93, 1
            )
            if similar:
                target = similar[0]
                await asyncio.to_thread(
                    self.store.merge_into, target["id"], text, importance, confidence
                )
                return {
                    "success": True, "id": target["id"], "created": False,
                    "message": f"Merged into existing memory #{target['id']}.",
                }

        memory_id, created = self.store.add_memory(
            kind, text, context=context, importance=importance, confidence=confidence,
            source=source, project=project, vector=vector, vector_model=model,
        )
        if memory_id is None:
            return {"success": False, "message": "I couldn't store that."}
        return {
            "success": True, "id": memory_id, "created": created,
            "message": f"{'Stored' if created else 'Reinforced'} memory #{memory_id}.",
        }

    async def recall(self, query: str, limit: int = 6, kinds: list = None) -> list:
        limit = max(1, min(20, int(limit or 6)))
        vectors, model = await self.embed_texts([query])
        query_vector = vectors[0] if vectors else None

        rows = await asyncio.to_thread(self.store.all_for_scoring)
        fts = dict(await asyncio.to_thread(self.store.search_fts, query, 60))
        fts_max = max(fts.values()) if fts else 0.0

        now = time.time()
        scored = []
        query_tokens = _content_tokens(query)
        for row in rows:
            if kinds and row["kind"] not in kinds:
                continue
            text_blob = f"{row['text']} {row['context']}"
            lexical = trigram_similarity(query, text_blob)
            semantic = 0.0
            if query_vector and row.get("vec") and row.get("vec_model") == model:
                semantic = max(0.0, cosine(query_vector, row["vec"]))

            similarity = (0.65 * semantic + 0.35 * lexical) if semantic else lexical
            fts_score = (fts.get(row["id"], 0.0) / fts_max) if fts_max else 0.0
            importance = float(row.get("importance") or 0.5)
            confidence = float(row.get("confidence") or 0.5)
            recency = _recency(row.get("last_seen") or row.get("updated_at") or 0, now)

            score = (
                0.45 * similarity
                + 0.20 * fts_score
                + 0.15 * importance
                + 0.10 * recency
                + 0.10 * confidence
            )
            # Ignore weak matches: without this, common trigrams ("the") and
            # embedding noise would make every memory look slightly relevant.
            if similarity < 0.15 and fts_score <= 0:
                continue
            # A semantic-only hit (no shared content word, no FTS hit) must be
            # genuinely strong, otherwise unrelated memories surface.
            overlap = bool(query_tokens & _content_tokens(f"{row['text']} {row['context']}"))
            if not overlap and fts_score <= 0 and semantic < 0.78:
                continue
            scored.append({
                "id": row["id"], "kind": row["kind"], "text": row["text"],
                "context": row.get("context", ""), "importance": importance,
                "confidence": confidence, "score": round(score, 4),
                "last_seen": row.get("last_seen"),
            })

        # Habits live in their own table but belong in recall results.
        for habit in self.store.list_habits(min_confidence=0.0, active_days=3650, limit=200):
            blob = f"{habit['pattern']} {habit['trigger']} {habit['action']}"
            lexical = trigram_similarity(query, blob)
            overlap = bool(query_tokens & _content_tokens(blob))
            if lexical < 0.15 and not overlap:
                continue
            if not overlap and lexical < 0.3:
                continue
            confidence = float(habit.get("confidence") or 0.5)
            score = (
                0.50 * lexical
                + 0.20 * confidence
                + 0.10 * _recency(habit.get("last_seen") or 0, now)
                + 0.10 * 0.8
            )
            scored.append({
                "id": f"habit:{habit['id']}", "kind": "habit",
                "text": habit["action"], "context": habit["trigger"],
                "importance": 0.8, "confidence": confidence,
                "score": round(score, 4), "last_seen": habit.get("last_seen"),
            })

        # Past-session summaries are searchable too (no embeddings for these;
        # lexical + recency is enough for a paragraph of prose).
        for episode in self.store.recent_episodes(limit=200):
            summary = (episode.get("summary") or "").strip()
            if not summary:
                continue
            lexical = trigram_similarity(query, summary)
            overlap = bool(query_tokens & _content_tokens(summary))
            if lexical < 0.15 and not overlap:
                continue
            if not overlap and lexical < 0.3:
                continue
            importance = float(episode.get("importance") or 0.5)
            score = (
                0.55 * lexical
                + 0.15 * importance
                + 0.10 * _recency(episode.get("created_at") or 0, now)
                + 0.10 * 0.6
            )
            scored.append({
                "id": f"episode:{episode['id']}", "kind": "episode",
                "text": summary, "context": episode.get("project") or "",
                "importance": importance, "confidence": 0.6,
                "score": round(score, 4), "last_seen": episode.get("created_at"),
            })

        scored.sort(key=lambda item: item["score"], reverse=True)
        top = scored[:limit]
        numeric_ids = [item["id"] for item in top if isinstance(item["id"], int)]
        if numeric_ids:
            await asyncio.to_thread(self.store.touch, numeric_ids)
        return top

    def forget(self, memory_id: int) -> bool:
        return self.store.delete_memory(int(memory_id))

    def wipe(self, kind: str = None) -> int:
        return self.store.wipe(kind)

    def stats(self) -> dict:
        data = self.store.stats()
        data["embeddings"] = self.embedder.status()
        data["reflection"] = self.extractor.status()
        data["pending_buffers"] = {project: len(items) for project, items in self._buffers.items() if items}
        data["db_path"] = self.store.path
        return data

    def export(self) -> dict:
        return self.store.export()

    # ── session context ──────────────────────────────────────

    def session_context(self) -> str:
        """Compact memory block injected once per session. Sync and fast."""
        self.ensure_startup()
        now = time.time()
        blocks = []

        facts = [
            memory for memory in self.store.list_memories(limit=60)
            if memory["kind"] in ("fact", "preference", "task")
        ]
        facts.sort(
            key=lambda memory: (memory["importance"] * memory["confidence"])
            * (0.5 + 0.5 * _recency(memory["last_seen"], now)),
            reverse=True,
        )

        fact_lines = []
        for memory in facts[:22]:
            age = self._age(memory["last_seen"])
            fact_lines.append(f"- [{memory['kind']}] {memory['text']} ({age})")
        if fact_lines:
            blocks.append("### Durable facts about the user\n" + "\n".join(fact_lines))

        habits = self.store.list_habits(min_confidence=0.45, active_days=120, limit=12)
        habit_lines = [
            f"- {habit['trigger'] or 'sometimes'}: {habit['action']} "
            f"(seen {habit['evidence']}x, confidence {habit['confidence']:.2f})"
            for habit in habits
        ]
        if habit_lines:
            blocks.append("### Learned habits\n" + "\n".join(habit_lines))

        episodes = self.store.recent_episodes(limit=3)
        episode_lines = []
        for episode in episodes:
            summary = (episode.get("summary") or "").strip()
            if summary:
                episode_lines.append(f"- {self._age(episode.get('created_at'))}: {summary}")
        if episode_lines:
            blocks.append("### Recent sessions\n" + "\n".join(episode_lines))

        notes = self.notes.get_system_prompt_context().strip()
        if notes:
            blocks.append("### Persona notes (USER.md / AGENT.md)\n" + notes)

        profile = self._profile_items_block()
        if profile:
            blocks.append("### Profile items\n" + profile)

        if not blocks:
            return ""

        blocks.append(
            "Use recall(query) when a question depends on something not listed here; "
            "never claim to remember something you can't find in this context or via recall."
        )

        budget = _env_int("MEMORY_CONTEXT_BUDGET", 6000)
        text = "\n\n".join(blocks)
        if len(text) > budget:
            text = text[:budget].rsplit("\n", 1)[0] + "\n...[memory context truncated]"
        return text

    @staticmethod
    def _age(ts) -> str:
        if not ts:
            return "unknown"
        days = int((time.time() - float(ts)) / 86400)
        if days <= 0:
            return "today"
        if days == 1:
            return "yesterday"
        if days < 30:
            return f"{days} days ago"
        if days < 365:
            return f"{days // 30} months ago"
        return f"{days // 365} years ago"

    # ── passive learning ─────────────────────────────────────

    def observe_message(self, sender: str, text: str, project: str = "") -> None:
        """Called for every complete chat message. Buffers and schedules
        background consolidation; never blocks and never raises."""
        if os.getenv("MEMORY_AUTO_LEARN", "1") in ("0", "false", "no"):
            return
        text = (text or "").strip()
        if not text:
            return

        project = project or "default"
        self._buffers[project].append({"sender": sender, "text": text[:2000], "ts": time.time()})
        self._buffer_started.setdefault(project, time.time())

        user_messages = sum(1 for item in self._buffers[project] if item["sender"] == "User")
        if user_messages >= _env_int("MEMORY_CONSOLIDATE_EVERY", 6):
            self._schedule_consolidation(project)

    def _schedule_consolidation(self, project: str):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = self._tasks.get(project)
        if task and not task.done():
            return
        task = loop.create_task(self.consolidate(project))
        self._tasks[project] = task

        def _finished(finished):
            if self._tasks.get(project) is finished:
                self._tasks.pop(project, None)
            if finished.cancelled():
                return
            error = finished.exception()
            if error:
                print(f"[memory] Background consolidation failed: {error}")

        task.add_done_callback(_finished)

    async def consolidate(self, project: str) -> dict:
        lock = self._locks.setdefault(project, asyncio.Lock())
        async with lock:
            messages = self._buffers.pop(project, [])
            started_at = self._buffer_started.pop(project, time.time())
            if len(messages) < 2:
                return {"memories": 0, "habits": 0, "episode": None}

            known = [
                memory["text"] for memory in self.store.list_memories(limit=25)
                if memory["kind"] in ("fact", "preference")
            ]
            result = await asyncio.to_thread(self.extractor.extract, messages, known, project)

            texts = [item["text"] for item in result.get("memories", [])]
            vectors, model = (None, "")
            if texts:
                vectors, model = await self.embed_texts(texts)
            vectors = vectors or []

            stored = 0
            for index, item in enumerate(result.get("memories", [])):
                vector = vectors[index] if index < len(vectors) else None
                kind = item.get("kind", "fact")

                if vector:
                    similar = self.store.find_similar(vector, model, kind, 0.93, 1)
                    if similar:
                        self.store.merge_into(
                            similar[0]["id"], item["text"],
                            item.get("importance", 0.55), item.get("confidence", 0.6),
                        )
                        stored += 1
                        continue

                memory_id, created = self.store.add_memory(
                    kind, item["text"],
                    context=item.get("context", ""),
                    importance=item.get("importance", 0.55),
                    confidence=item.get("confidence", 0.6),
                    source="reflection", project=project,
                    vector=vector, vector_model=model if vector else "",
                )
                if memory_id:
                    stored += 1

            habit_count = 0
            for habit in result.get("habits", []):
                habit_id = self.store.upsert_habit(
                    habit.get("pattern", ""), habit.get("trigger", ""),
                    habit.get("action", ""), confidence=habit.get("confidence", 0.55),
                    evidence=1, source="reflection", increment=True,
                )
                if habit_id:
                    habit_count += 1

            summary = (result.get("episode") or "").strip()
            if summary:
                episode_vectors, episode_model = await self.embed_texts([summary])
                self.store.add_episode(
                    summary, project=project, started_at=started_at, ended_at=time.time(),
                    importance=0.5,
                    vector=episode_vectors[0] if episode_vectors else None,
                    vector_model=episode_model if episode_vectors else "",
                )

            self.store.set_meta("last_consolidated_at", time.time())
            return {"memories": stored, "habits": habit_count, "episode": summary or None}

    async def consolidate_pending(self, fast: bool = False) -> int:
        """Consolidates every project with buffered messages.

        `fast=True` uses the offline heuristics only (no network) and is meant
        for shutdown, where waiting for an LLM call would lose the buffer.
        """
        processed = 0
        for project in list(self._buffers):
            if not self._buffers.get(project):
                continue
            if fast:
                messages = self._buffers.pop(project, [])
                started_at = self._buffer_started.pop(project, time.time())
                if len(messages) >= 2:
                    self._apply_heuristic(project, messages, started_at)
                processed += 1
            else:
                try:
                    await self.consolidate(project)
                    processed += 1
                except Exception as exc:
                    print(f"[memory] Could not consolidate '{project}': {exc}")
        return processed

    def _apply_heuristic(self, project: str, messages, started_at: float) -> None:
        result = heuristic_extract(messages)
        for item in result.get("memories", []):
            self.store.add_memory(
                item.get("kind", "fact"), item["text"],
                context=item.get("context", ""),
                importance=item.get("importance", 0.55),
                confidence=item.get("confidence", 0.4),
                source="shutdown", project=project,
            )
        summary = (result.get("episode") or "").strip()
        if summary:
            self.store.add_episode(summary, project=project, started_at=started_at,
                                   ended_at=time.time(), importance=0.4)
        self.store.set_meta("last_consolidated_at", time.time())

    # ── habit mining ─────────────────────────────────────────

    def record_tool(self, name: str, args: dict = None, project: str = "") -> None:
        if not name or name in _TOOL_EVENT_SKIP:
            return
        detail = ""
        if isinstance(args, dict):
            # Only the argument *names* are recorded. Tool arguments can contain
            # email bodies, paths or personal data; habits only need "what/when".
            detail = json.dumps(
                sorted(key for key in args if not _SENSITIVE_KEYS.search(str(key))),
                ensure_ascii=False,
            )[:200]
        try:
            self.store.add_event("tool", name, detail, project)
        except Exception as exc:
            print(f"[memory] Could not record tool event: {exc}")

    def mine_habits(self, days: int = 90, min_count: int = 3, min_days: int = 3) -> list:
        """Turns repeated tool usage into habitual patterns."""
        mined = []
        for row in self.store.tool_frequency(days=days, min_count=min_count):
            if row["days_seen"] < min_days:
                continue
            bucket = _BUCKETS[max(0, min(7, int(row["bucket"])))]
            day_type = "weekend" if row["weekend"] else "weekday"
            trigger = f"{day_type} {bucket}"
            pattern = row["name"]
            human = pattern.replace("_", " ")
            period = _PERIOD_PHRASES.get(bucket, bucket)
            action = f"Usually uses {human} {period} on {day_type}s"
            confidence = min(0.85, 0.35 + 0.07 * row["count"])
            habit_id = self.store.upsert_habit(
                pattern, trigger, action, confidence=confidence,
                evidence=row["count"], source="usage-mining",
            )
            mined.append({
                "id": habit_id, "pattern": pattern, "trigger": trigger,
                "count": row["count"], "confidence": round(confidence, 2),
            })
        return mined

    # ── maintenance ──────────────────────────────────────────

    def ensure_startup(self):
        if os.getenv("MEMORY_MAINTENANCE", "1") in ("0", "false", "no"):
            return
        if self._startup_task is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._startup_task = loop.create_task(self.startup_maintenance())

    async def startup_maintenance(self) -> dict:
        summary = {"habits_mined": 0, "events_pruned": 0, "embeddings_backfilled": 0,
                   "backup_created": False}
        try:
            summary["habits_mined"] = len(await asyncio.to_thread(self.mine_habits))
            summary["events_pruned"] = await asyncio.to_thread(self.store.prune_events, 180)
            summary["embeddings_backfilled"] = await self._backfill_embeddings()
            summary["backup_created"] = await asyncio.to_thread(self.store.backup)
        except Exception as exc:
            print(f"[memory] Maintenance warning: {exc}")
        return summary

    async def _backfill_embeddings(self, limit: int = 40) -> int:
        rows = [memory for memory in self.store.list_memories(limit=200) if not memory.get("vec")]
        rows = rows[:limit]
        if not rows:
            return 0

        texts = [memory["text"] for memory in rows]
        vectors, model = await self.embed_texts(texts)
        if not vectors:
            return 0

        count = 0
        for memory, vector in zip(rows, vectors):
            if not vector:
                continue
            self.store.set_vector(memory["id"], vector, model)
            count += 1
        return count

    def _profile_items_block(self) -> str:
        """Surfaces the curated 'about_sir' structured items without copying
        them into the new memory store (single source of truth, no duplicates)."""
        path = _BACKEND_DIR / "structured_data.json"
        if not path.exists():
            return ""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return ""
        items = (data.get("about_sir") or {}).get("items") or {}
        lines = [
            f"- {name.replace('_', ' ').capitalize()}: {item.get('value') if isinstance(item, dict) else item}"
            for name, item in items.items()
            if (item.get("value") if isinstance(item, dict) else item)
        ]
        return "\n".join(lines[:20])


# The plugin's one canonical engine, reachable from any module or route
# without importing the plugin package (which would create a cycle).
get_memory_engine = lazy_singleton(lambda: MemoryEngine())
