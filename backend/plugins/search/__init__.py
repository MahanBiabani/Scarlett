"""
Web search plugin: general web search and news search via DuckDuckGo (the
`ddgs` package). No API key required, so this works on every plan.

`ddgs` scrapes DuckDuckGo's public results rather than calling a paid API, so
occasional rate limits or empty pages are expected. Every call retries a few
times with backoff before giving up and returning a clear message, matching
the "missing backend returns a clear message" convention of the other
plugins instead of raising.
"""

import asyncio

from ddgs import DDGS
from ddgs.exceptions import DDGSException

from plugins.base import tool

MAX_RESULTS_CAP = 10
RETRIES = 3
BACKOFF_SECONDS = 1.5


async def _search_with_retries(kind: str, query: str, max_results: int):
    """Runs a DDGS search (text or news) off the event loop, with retries."""

    def _inner():
        with DDGS() as ddgs:
            if kind == "news":
                return list(ddgs.news(query, max_results=max_results))
            return list(ddgs.text(query, max_results=max_results))

    last_error = None
    for attempt in range(RETRIES):
        try:
            return await asyncio.to_thread(_inner)
        except DDGSException as exc:
            last_error = exc
            await asyncio.sleep(BACKOFF_SECONDS * (attempt + 1))
    raise last_error


def _format_results(results, kind: str) -> str:
    if not results:
        return "No results found."

    blocks = []
    for r in results:
        if kind == "news":
            blocks.append(
                f"Title: {r.get('title', '')}\n"
                f"Source: {r.get('source', '')} ({r.get('date', '')})\n"
                f"URL: {r.get('url', r.get('href', ''))}\n"
                f"Summary: {r.get('body', '')}"
            )
        else:
            blocks.append(
                f"Title: {r.get('title', '')}\n"
                f"URL: {r.get('href', '')}\n"
                f"Summary: {r.get('body', '')}"
            )
    return "\n\n".join(blocks)


@tool(
    name="web_search",
    description=(
        "Searches the web for current information not in the model's training data: "
        "recent events, specific facts, prices, documentation, anything that needs "
        "verification. Returns a list of titles, URLs and short summaries."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "query": {
                "type": "STRING",
                "description": "The search query.",
            },
            "max_results": {
                "type": "INTEGER",
                "description": "How many results to return (1-10). Defaults to 5.",
            },
        },
        "required": ["query"],
    },
)
async def web_search(ctx, fc):
    query = (fc.args.get("query") or "").strip()
    if not query:
        return "Give me something to search for."

    try:
        max_results = int(fc.args.get("max_results") or 5)
    except (TypeError, ValueError):
        max_results = 5
    max_results = max(1, min(MAX_RESULTS_CAP, max_results))

    try:
        results = await _search_with_retries("text", query, max_results)
    except DDGSException as exc:
        return f"Search failed: {str(exc)[:200]}"

    return _format_results(results, "text")


@tool(
    name="news_search",
    description=(
        "Searches recent news articles for a topic. Use this instead of web_search "
        "when the user wants current/breaking news rather than general web results."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "query": {
                "type": "STRING",
                "description": "The news topic or query.",
            },
            "max_results": {
                "type": "INTEGER",
                "description": "How many articles to return (1-10). Defaults to 5.",
            },
        },
        "required": ["query"],
    },
)
async def news_search(ctx, fc):
    query = (fc.args.get("query") or "").strip()
    if not query:
        return "Give me a topic to search news for."

    try:
        max_results = int(fc.args.get("max_results") or 5)
    except (TypeError, ValueError):
        max_results = 5
    max_results = max(1, min(MAX_RESULTS_CAP, max_results))

    try:
        results = await _search_with_retries("news", query, max_results)
    except DDGSException as exc:
        return f"News search failed: {str(exc)[:200]}"

    return _format_results(results, "news")
