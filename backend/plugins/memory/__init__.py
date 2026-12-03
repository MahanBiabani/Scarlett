from pathlib import Path

from plugins.base import tool, lazy_singleton
from .item_store import ItemStore
from .notes import NoteStore
from .engine import MemoryEngine, get_memory_engine

_BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/

get_item_store = lazy_singleton(lambda: ItemStore(str(_BASE_DIR / "structured_data.json")))
get_note_store = lazy_singleton(lambda: NoteStore(str(_BASE_DIR / "memory_notes")))


# ═══════════════════════════════════════════════════════════════
# Long-term memory (facts, preferences, habits, episodes)
# ═══════════════════════════════════════════════════════════════

@tool(
    name="remember",
    description=(
        "Stores one durable thing worth remembering in future conversations: a fact about the user, "
        "a stable preference, a commitment, or a recurring habit. Use it when the user explicitly "
        "asks you to remember something, or when they reveal something clearly important (names, "
        "relationships, health, strong likes/dislikes, routines). Do not use it for one-off commands "
        "or small talk - the automatic memory system already captures most of it."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "text": {
                "type": "STRING",
                "description": "The memory, written in the third person, specific and self-contained, e.g. 'The user is allergic to peanuts' or 'The user's sister is called Sara'.",
            },
            "kind": {
                "type": "STRING",
                "description": "'fact' for durable facts, 'preference' for tastes/routines, 'task' for an open commitment.",
                "enum": ["fact", "preference", "task"],
            },
            "context": {
                "type": "STRING",
                "description": "Optional when/where this applies, e.g. 'only at work' or 'since 2025'.",
            },
            "importance": {
                "type": "NUMBER",
                "description": "0.3 trivia, 0.5 useful, 0.7 stable preference, 0.9 identity/health/relationships.",
            },
        },
        "required": ["text"],
    },
)
async def remember(ctx, fc):
    result = await get_memory_engine().remember(
        kind=fc.args.get("kind") or "fact",
        text=fc.args.get("text") or "",
        context=fc.args.get("context") or "",
        importance=fc.args.get("importance", 0.6),
        source="assistant",
        project=getattr(getattr(ctx, "project_manager", None), "current_project", ""),
    )
    return result.get("message", "Stored.")


@tool(
    name="recall",
    description=(
        "Searches your long-term memory (facts, preferences, habits, past sessions) for anything "
        "relevant to a query. Use it before saying you don't know something about the user, before "
        "guessing a preference, or when the user refers to something from a past conversation."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "query": {
                "type": "STRING",
                "description": "What to look for, in natural language - e.g. 'sister birthday', 'coffee order', 'printer setup'.",
            },
            "limit": {
                "type": "INTEGER",
                "description": "Maximum results, 1-10. Defaults to 6.",
            },
        },
        "required": ["query"],
    },
)
async def recall(ctx, fc):
    query = (fc.args.get("query") or "").strip()
    if not query:
        return "What should I search my memory for?"

    results = await get_memory_engine().recall(query, limit=fc.args.get("limit", 6))
    if not results:
        return f"Nothing in memory matched '{query}'."

    engine = get_memory_engine()
    lines = [f"Memories matching '{query}':"]
    for item in results:
        age = engine._age(item.get("last_seen"))
        lines.append(
            f"- #{item['id']} [{item['kind']}, {age}, relevance {item['score']:.2f}] {item['text']}"
            + (f" (context: {item['context']})" if item.get("context") else "")
        )
    return "\n".join(lines)


@tool(
    name="forget_memory",
    description=(
        "Permanently deletes one memory or learned habit by its ID (get the ID from recall, "
        "list_memories or list_habits). Use when the user asks you to forget something, or when a "
        "stored memory is wrong."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "memory_id": {
                "type": "STRING",
                "description": "The ID shown by recall/list_memories (a number) or recall/list_habits for habits ('habit:12').",
            }
        },
        "required": ["memory_id"],
    },
    requires_confirmation=True,
)
async def forget_memory(ctx, fc):
    raw = str(fc.args.get("memory_id") or "").strip()
    engine = get_memory_engine()

    if raw.lower().startswith("habit:"):
        try:
            habit_id = int(raw.split(":", 1)[1])
        except (TypeError, ValueError):
            return "That habit ID doesn't look right."
        deleted = engine.store.delete_habit(habit_id)
        return f"Habit #{habit_id} deleted." if deleted else f"I found no habit with ID {habit_id}."

    if raw.lower().startswith("episode:"):
        try:
            episode_id = int(raw.split(":", 1)[1])
        except (TypeError, ValueError):
            return "That episode ID doesn't look right."
        deleted = engine.store.delete_episode(episode_id)
        return f"Session summary #{episode_id} deleted." if deleted else f"I found no session summary with ID {episode_id}."

    try:
        memory_id = int(raw)
    except (TypeError, ValueError):
        return "I need a memory ID from recall or list_memories."
    deleted = engine.forget(memory_id)
    return f"Memory #{memory_id} deleted." if deleted else f"I found no memory with ID {memory_id}."


@tool(
    name="list_memories",
    description=(
        "Lists stored long-term memories, strongest/most recent first. Use to review what you know "
        "about the user, or to find an ID to delete. Filter by kind optionally."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "kind": {
                "type": "STRING",
                "description": "Optional filter.",
                "enum": ["fact", "preference", "task"],
            },
            "limit": {"type": "INTEGER", "description": "Maximum results, 1-30. Defaults to 15."},
        },
    },
)
async def list_memories(ctx, fc):
    kind = fc.args.get("kind")
    try:
        limit = max(1, min(30, int(fc.args.get("limit") or 15)))
    except (TypeError, ValueError):
        limit = 15

    memories = get_memory_engine().store.list_memories(kind=kind, limit=limit)
    if not memories:
        return "No memories stored yet."

    lines = [f"{len(memories)} memories:"]
    for memory in memories:
        lines.append(f"- #{memory['id']} [{memory['kind']}, importance {memory['importance']:.2f}] {memory['text']}")
    return "\n".join(lines)


@tool(
    name="list_habits",
    description=(
        "Lists habits and routines learned from repeated behaviour (e.g. what the user usually does "
        "at certain times). Use when the user asks what you've noticed about their routines, or "
        "before suggesting something that should fit their schedule."
    ),
    parameters={"type": "OBJECT", "properties": {}},
)
async def list_habits(ctx, fc):
    habits = get_memory_engine().store.list_habits(min_confidence=0.35, limit=25)
    if not habits:
        return "No habits learned yet - they appear after repeated behaviour."

    lines = ["Learned habits:"]
    for habit in habits:
        lines.append(
            f"- {habit['trigger'] or 'sometimes'}: {habit['action']} "
            f"(evidence {habit['evidence']}x, confidence {habit['confidence']:.2f})"
        )
    return "\n".join(lines)


@tool(
    name="record_habit",
    description=(
        "Records a routine the user has stated explicitly, e.g. 'I always work out on Monday "
        "mornings'. Use only for genuinely recurring patterns, not one-off plans."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "pattern": {"type": "STRING", "description": "Short stable name for the habit, e.g. 'monday workout'."},
            "trigger": {"type": "STRING", "description": "When it happens, e.g. 'Monday mornings'."},
            "action": {"type": "STRING", "description": "What the user does, phrased as a sentence."},
            "confidence": {"type": "NUMBER", "description": "0-1 confidence. Defaults to 0.7."},
        },
        "required": ["pattern", "trigger", "action"],
    },
)
async def record_habit(ctx, fc):
    habit_id = get_memory_engine().store.upsert_habit(
        fc.args.get("pattern") or "",
        fc.args.get("trigger") or "",
        fc.args.get("action") or "",
        confidence=fc.args.get("confidence", 0.7),
        evidence=1, source="assistant", increment=True,
    )
    if not habit_id:
        return "I need a pattern, a trigger and an action to record a habit."
    return f"Habit #{habit_id} recorded."


@tool(
    name="memory_stats",
    description="Reports how much the assistant remembers: memory counts, habits, episodes, embedding status.",
    parameters={"type": "OBJECT", "properties": {}},
)
async def memory_stats(ctx, fc):
    stats = get_memory_engine().stats()
    kinds = ", ".join(f"{kind}: {count}" for kind, count in sorted(stats.get("by_kind", {}).items())) or "none"
    embeddings = stats.get("embeddings", {})
    return (
        f"Memories: {stats.get('memories', 0)} ({kinds}). "
        f"Habits: {stats.get('habits', 0)}. Sessions summarised: {stats.get('episodes', 0)}. "
        f"Tool events: {stats.get('events', 0)}. "
        f"Semantic search: {embeddings.get('provider') or 'keyword-only'}."
    )


# ═══════════════════════════════════════════════════════════════
# Structured items: contacts, addresses, folders, emails, credentials, ...
# ═══════════════════════════════════════════════════════════════

@tool(
    name="read_categories",
    description="Lists all available structured-data categories (e.g. contacts, places).",
    parameters={"type": "OBJECT", "properties": {}},
)
async def read_categories(ctx, fc):
    return await get_item_store().read_categories()


@tool(
    name="read_category_items",
    description="Returns all items stored inside a specific category.",
    parameters={
        "type": "OBJECT",
        "properties": {"category_name": {"type": "STRING", "description": "The name of the category to read."}},
        "required": ["category_name"],
    },
)
async def read_category_items(ctx, fc):
    return await get_item_store().read_category_items(fc.args["category_name"])


@tool(
    name="add_category",
    description="Creates a new category for organizing structured items.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "category_name": {"type": "STRING", "description": "The name of the new category."},
            "description": {"type": "STRING", "description": "A description of what this category contains."},
        },
        "required": ["category_name", "description"],
    },
)
async def add_category(ctx, fc):
    return await get_item_store().add_category(fc.args["category_name"], fc.args["description"])


@tool(
    name="add_item",
    description=(
        "Adds a structured, named, addressable piece of data - a phone number, address, "
        "folder path, email, credential - under a category. Use this rather than a note "
        "whenever the data has a clear name and a single value someone might look up later."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "category_name": {"type": "STRING", "description": "The category to add the item to."},
            "item_name": {"type": "STRING", "description": "The name of the item."},
            "value": {"type": "STRING", "description": "The value or content of the item."},
        },
        "required": ["category_name", "item_name", "value"],
    },
)
async def add_item(ctx, fc):
    return await get_item_store().add_item(fc.args["category_name"], fc.args["item_name"], fc.args["value"])


@tool(
    name="item_exists",
    description="Checks if an item exists in a category.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "category_name": {"type": "STRING", "description": "The category name to check in."},
            "item_name": {"type": "STRING", "description": "The item name to search for."},
        },
        "required": ["category_name", "item_name"],
    },
)
async def item_exists(ctx, fc):
    exists = await get_item_store().item_exists(fc.args["category_name"], fc.args["item_name"])
    return "Yes, it exists." if exists else "No, it does not exist."


@tool(
    name="search_item",
    description="Searches structured items across all categories by name or value (contacts, addresses, folders, etc).",
    parameters={
        "type": "OBJECT",
        "properties": {"query": {"type": "STRING", "description": "The search query string."}},
        "required": ["query"],
    },
)
async def search_item(ctx, fc):
    return await get_item_store().search_item(fc.args["query"])


@tool(
    name="update_item",
    description="Updates the value of an existing structured item.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "category_name": {"type": "STRING", "description": "The category containing the item."},
            "item_name": {"type": "STRING", "description": "The name of the item to update."},
            "new_value": {"type": "STRING", "description": "The new value for the item."},
        },
        "required": ["category_name", "item_name", "new_value"],
    },
)
async def update_item(ctx, fc):
    return await get_item_store().update_item(fc.args["category_name"], fc.args["item_name"], fc.args["new_value"])


@tool(
    name="remove_item",
    description="Removes a structured item from a category.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "category_name": {"type": "STRING", "description": "The category containing the item."},
            "item_name": {"type": "STRING", "description": "The name of the item to remove."},
        },
        "required": ["category_name", "item_name"],
    },
    requires_confirmation=True,
)
async def remove_item(ctx, fc):
    return await get_item_store().remove_item(fc.args["category_name"], fc.args["item_name"])


# ═══════════════════════════════════════════════════════════════
# Notes: small .md files folded into the system prompt (USER.md, AGENT.md,
# or any other name the model picks). NOT for structured/high-volume data -
# see add_item above for that.
# ═══════════════════════════════════════════════════════════════

@tool(
    name="write_note",
    description=(
        "Overwrites a persistent .md note (e.g. USER.md, AGENT.md) that gets loaded into "
        "every future session's context. Use for durable, narrative facts/preferences/persona "
        "notes worth Scarlett always knowing - not for structured lookup data (use add_item) "
        "and not for anything that only matters this turn."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING", "description": "Note filename, e.g. 'USER.md' or 'AGENT.md'."},
            "content": {"type": "STRING", "description": "Full replacement content for the note, in markdown."},
        },
        "required": ["name", "content"],
    },
)
async def write_note(ctx, fc):
    return get_note_store().write(fc.args["name"], fc.args["content"])


@tool(
    name="append_note",
    description="Appends one line/fact to an existing .md note without rewriting the whole thing.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING", "description": "Note filename, e.g. 'USER.md'."},
            "line": {"type": "STRING", "description": "The line to append."},
        },
        "required": ["name", "line"],
    },
)
async def append_note(ctx, fc):
    return get_note_store().append(fc.args["name"], fc.args["line"])


@tool(
    name="read_note",
    description="Reads the full current content of a .md note.",
    parameters={
        "type": "OBJECT",
        "properties": {"name": {"type": "STRING", "description": "Note filename, e.g. 'USER.md'."}},
        "required": ["name"],
    },
)
async def read_note(ctx, fc):
    return get_note_store().read(fc.args["name"])


@tool(
    name="list_notes",
    description="Lists all existing .md notes by filename.",
    parameters={"type": "OBJECT", "properties": {}},
)
async def list_notes(ctx, fc):
    names = get_note_store().list_notes()
    return f"Notes: {', '.join(names)}" if names else "No notes yet."
