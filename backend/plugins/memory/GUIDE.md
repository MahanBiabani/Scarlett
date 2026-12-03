# Memory plugin

Scarlett has three complementary memory layers. Pick the lightest one that fits:

| Layer | What it holds | Tools |
|---|---|---|
| **Long-term memory** (new) | Facts, preferences, habits, past-session summaries; searched semantically | `remember`, `recall`, `forget_memory`, `list_memories`, `list_habits`, `record_habit`, `memory_stats` |
| **Structured items** | Discrete named values: contacts, addresses, paths, logins | `read_categories`, `read_category_items`, `add_item`, `search_item`, `update_item`, ... |
| **Notes** | Small `.md` persona files (`USER.md`, `AGENT.md`) injected into every session | `write_note`, `append_note`, `read_note`, `list_notes` |

## What you already receive automatically

At the start of every session you are given a compact block containing:
the strongest durable facts, learned habits, the last few session summaries, and the persona notes.
You do **not** need to call `recall` to "check" something that is already in that block.

## Long-term memory

- `recall(query)` — hybrid search over facts, preferences, habits and past sessions. Habit results use
  `habit:<id>` IDs. Call it when the user refers to an earlier conversation or asks something personal
  you don't see in context. Prefer one good query over many; results include IDs and relevance scores.
- `remember(text, kind, context, importance)` — explicit save. Write it as a **self-contained third-person
  sentence** ("The user's sister is called Sara"), never as a fragment ("sister Sara"). Use it when the
  user says "remember this", corrects you about themselves, or reveals something clearly durable
  (relationships, health, strong preferences, commitments). Importance: 0.9 identity/health,
  0.7 stable preference, 0.5 useful context, 0.3 trivia.
- `forget_memory(id)` — deletes one memory, or a habit/session summary if given `habit:<id>` /
  `episode:<id>` from `recall`. Get the ID first and show the user what will be deleted; it requires
  confirmation.
- `list_memories(kind?)` / `list_habits()` — for "what do you remember about me?" and "what have you
  noticed about my routine?".
- `record_habit(pattern, trigger, action)` — only for routines the user states explicitly. Habits that
  emerge from repeated behaviour are detected automatically from tool usage; don't fabricate them.

### Automatic learning (don't duplicate it manually)

After a few user turns, a background reflection pass summarises the conversation into memories and an
episode summary. So do **not** call `remember` for every interesting sentence - trust the background pass
for ordinary conversation, and use `remember` for things that must not be missed or that the pass may
misread (exact spelling of names, medical details, explicit "remember that..."). Never announce that you
"stored it in memory"; just use it later.

## Structured items vs long-term memory

Use `add_item` when the value has **a name and one value** someone will look up by name (a phone
number, a folder path, an email address). Use `remember` for statements, context, preferences and
anything you would naturally describe in a sentence. Search semantically before adding either:
`search_item` for items, `recall` for memories.

## Notes

Use notes only for durable persona/narrative guidance that must be in **every** session's context
("always answer code questions with examples", "prefers British spelling"). They have a byte cap -
if a write is rejected, trim first. Anything lookup-shaped belongs in items or long-term memory.

## Privacy rules

- Never store passwords, API keys, tokens or card numbers. Saying "the user has a GitHub account" is
  fine; the credential is not.
- If the user asks what you know, list it accurately from the tools - don't invent memories.
- If the user asks you to forget something, find it with `recall` first, show them what will be deleted,
  and only delete after confirmation.
- When the user corrects a fact about themselves, do not keep both versions: `recall` the old one,
  `remember` the corrected one, then offer to `forget_memory` the stale one.
- Never claim to remember something that isn't in the injected context or returned by `recall`.
- The memory database lives in `backend/memory_store/` (never committed). It is backed up once a day
  to `memory.db.bak`, and any remaining conversation buffer is flushed if Scarlett is stopped or the
  app is closed.
