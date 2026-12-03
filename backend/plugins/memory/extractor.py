"""
Turns conversation turns into durable memories.

Primary path: a Gemini text model returns strict JSON with candidate
memories, habits and a one-paragraph episode summary, given the facts we
already know (so it doesn't re-store duplicates).

Fallback path: regex heuristics for explicit statements ("I always ...",
"my X is ...", "remember that ..."). It's deliberately conservative - the
goal is to lose nothing important when the API is unavailable, not to
replace the model.
"""

import json
import os
import re
import threading
import time

_MODEL_CANDIDATES = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
_ALLOWED_KINDS = {"fact", "preference", "task"}

_SYSTEM_PROMPT = """You are the long-term memory consolidation module of a personal assistant.
You receive a fragment of a conversation between the user and Scarlett, plus a list of facts
already known. Extract ONLY information that is durable and useful in future conversations.

Rules:
- Never store secrets: passwords, API keys, tokens, card numbers. You may note that an account exists.
- Do not store transient commands, one-off questions, or things Scarlett said about herself.
- Rewrite in the third person, concise and specific: "The user's sister is called Sara.",
  "The user usually works late on Fridays." Preserve exact names, paths, numbers and dates.
- A preference must describe a stable taste or habit, not a single choice in this conversation.
- If a statement contradicts a known fact, emit the corrected fact and mention the change in `context`.
- Skip anything already covered by the known facts.
- Habits are recurring patterns: when something usually happens (trigger) and what the user does
  (action). Only emit one if the conversation shows repetition or a self-declared routine.
- If there is nothing worth remembering, return empty lists.

Return JSON exactly in this shape:
{
  "memories": [
    {"kind": "fact|preference|task", "text": "...", "context": "...", "importance": 0.0, "confidence": 0.0}
  ],
  "habits": [
    {"pattern": "short-name", "trigger": "when it happens", "action": "what the user does", "confidence": 0.0}
  ],
  "episode": "One or two sentences summarising what happened in this fragment."
}

importance: 0.9 identity/relationships/health, 0.7 stable preferences and routines,
0.5 useful project context, 0.3 trivia. confidence: how sure the statement is (0-1)."""


def _clamp(value, low=0.0, high=1.0, default=0.5):
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return default


def _clean_text(value, limit=500):
    text = re.sub(r"\s+", " ", str(value or "")).strip().strip('"').strip("'")
    return text[:limit]


def _extract_json(raw: str):
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except Exception:
        pass
    # Tolerate prose around the JSON object.
    start = raw.find("{")
    if start == -1:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(raw[start:])
        return value
    except Exception:
        return None


class Extractor:
    def __init__(self):
        self._client = None
        self._model = None
        self._cooldown_until = 0.0
        self._lock = threading.Lock()

    def status(self) -> dict:
        return {"model": self._model, "cooldown_seconds": max(0, int(self._cooldown_until - time.time()))}

    def extract(self, messages, known_facts=None, project: str = "") -> dict:
        """Returns {"memories": [...], "habits": [...], "episode": str}.

        Never raises: on any LLM failure it falls back to heuristics.
        """
        fallback = heuristic_extract(messages)
        if os.getenv("MEMORY_REFLECTION", "1") in ("0", "false", "no"):
            return fallback

        if time.time() >= self._cooldown_until:
            try:
                result = self._extract_with_llm(messages, known_facts or [], project)
                if result is not None:
                    return self._sanitize(result, fallback)
            except Exception as exc:
                text = str(exc)
                cooldown = 3600 if any(code in text for code in ("401", "403", "API key", "PERMISSION_DENIED")) else 300
                self._cooldown_until = time.time() + cooldown
                print(f"[memory] Reflection unavailable for now: {text[:200]}")

        return fallback

    # ── LLM path ─────────────────────────────────────────────

    def _ensure_client(self):
        if self._client is not None:
            return
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=os.getenv("GEMINI_API_KEY"),
            http_options=types.HttpOptions(api_version="v1beta"),
        )

    def _extract_with_llm(self, messages, known_facts, project):
        if not os.getenv("GEMINI_API_KEY"):
            raise RuntimeError("GEMINI_API_KEY is not set")

        with self._lock:
            self._ensure_client()

        transcript = "\n".join(
            f"{'User' if message.get('sender') == 'User' else 'Scarlett'}: {message.get('text', '')[:1200]}"
            for message in messages[-30:]
        )
        facts_block = "\n".join(f"- {fact[:220]}" for fact in known_facts[:25]) or "(none yet)"

        prompt = (
            f"Project: {project or 'unspecified'}\n\n"
            f"Known facts:\n{facts_block}\n\n"
            f"Conversation fragment:\n{transcript}\n\n"
            "Extract memories, habits and an episode summary as JSON."
        )

        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=0.2,
            max_output_tokens=1500,
            response_mime_type="application/json",
        )

        models = [os.getenv("MEMORY_MODEL")] if os.getenv("MEMORY_MODEL") else []
        models.extend(_MODEL_CANDIDATES)
        if self._model:
            models.insert(0, self._model)

        last_error = None
        for model in models:
            if not model:
                continue
            try:
                response = self._client.models.generate_content(
                    model=model, contents=prompt, config=config
                )
                parsed = _extract_json(getattr(response, "text", "") or "")
                if parsed is None:
                    raise ValueError("model returned no JSON")
                self._model = model
                return parsed
            except Exception as exc:
                last_error = exc
                continue

        raise RuntimeError(f"no memory model worked: {last_error}")

    def _sanitize(self, result, fallback: dict) -> dict:
        memories = []
        for item in (result.get("memories") or [])[:10]:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind") if item.get("kind") in _ALLOWED_KINDS else "fact"
            text = _clean_text(item.get("text"))
            if len(text) < 3:
                continue
            memories.append({
                "kind": kind,
                "text": text,
                "context": _clean_text(item.get("context"), 300),
                "importance": _clamp(item.get("importance"), default=0.55),
                "confidence": _clamp(item.get("confidence"), default=0.65),
            })

        habits = []
        for item in (result.get("habits") or [])[:6]:
            if not isinstance(item, dict):
                continue
            pattern = _clean_text(item.get("pattern"), 120)
            action = _clean_text(item.get("action"), 300)
            if not pattern or not action:
                continue
            habits.append({
                "pattern": pattern,
                "trigger": _clean_text(item.get("trigger"), 160),
                "action": action,
                "confidence": _clamp(item.get("confidence"), default=0.55),
            })

        episode = _clean_text(result.get("episode"), 800) or fallback.get("episode", "")

        # If the model returned nothing usable, keep whatever the heuristics found.
        if not memories:
            memories = fallback.get("memories", [])
        if not habits:
            habits = fallback.get("habits", [])
        return {"memories": memories, "habits": habits, "episode": episode}


# ─────────────────────────────────────────────────────────────
# Heuristic fallback
# ─────────────────────────────────────────────────────────────

_HEURISTICS = [
    # (regex, kind, importance)
    (re.compile(r"\b(?:remember|note|keep in mind) that\s+(.{5,300})", re.IGNORECASE), "fact", 0.75),
    (re.compile(r"\bdon'?t forget (?:that\s+)?(.{5,300})", re.IGNORECASE), "task", 0.65),
    (re.compile(r"\bcall me\s+(.{1,60}?)[.!?]?$", re.IGNORECASE), "preference", 0.8),
    (re.compile(r"\bmy ([\w][\w \-]{1,40}?) is\s+(.{2,200})", re.IGNORECASE), "fact", 0.7),
    (re.compile(r"\bi (?:always|usually|never|tend to)\s+(.{3,220})", re.IGNORECASE), "preference", 0.6),
    (re.compile(r"\bi (?:prefer|like|love|enjoy|hate|dislike|can'?t stand)\s+(.{2,220})", re.IGNORECASE), "preference", 0.6),
    (re.compile(r"\bi'?m (?:allergic to|based in|working on|learning)\s+(.{2,220})", re.IGNORECASE), "fact", 0.7),
]


def _sentence(text: str) -> str:
    text = text.strip().strip('"').strip("'").rstrip(".!? ")
    return text


def heuristic_extract(messages) -> dict:
    """Conservative regex extraction for explicit, durable statements."""
    memories = []
    seen = set()

    def add(kind, text, importance):
        text = _clean_text(text, 300)
        key = re.sub(r"[^\w]", "", text.lower())
        if len(text) < 4 or key in seen:
            return
        seen.add(key)
        memories.append({
            "kind": kind, "text": text, "context": "",
            "importance": importance, "confidence": 0.4,
        })

    for message in messages:
        if message.get("sender") != "User":
            continue
        text = (message.get("text") or "").strip()
        if not text or text.endswith("?"):
            continue

        for pattern, kind, importance in _HEURISTICS:
            match = pattern.search(text)
            if not match:
                continue

            if pattern.pattern.startswith(r"\bcall me"):
                add("preference", f"The user prefers to be called {_sentence(match.group(1))}.", importance)
            elif pattern.pattern.startswith(r"\bmy "):
                add("fact", f"The user's {_sentence(match.group(1))} is {_sentence(match.group(2))}.", importance)
            elif pattern.pattern.startswith(r"\bi'?m "):
                add("fact", f"The user is {_sentence(match.group(1))}.", importance)
            elif "that" in pattern.pattern[:40]:
                add(kind, _sentence(match.group(1)), importance)
            else:
                add(kind, f"The user said: \"{_sentence(text)}\"", importance)
            break

    if len(memories) > 6:
        memories = sorted(memories, key=lambda item: item["importance"], reverse=True)[:6]

    user_lines = [
        message.get("text", "").strip()
        for message in messages
        if message.get("sender") == "User" and message.get("text", "").strip()
    ]
    episode = ""
    if user_lines:
        joined = " | ".join(user_lines[:3])
        episode = _clean_text(f"Conversation about: {joined}", 500)

    return {"memories": memories, "habits": [], "episode": episode}
