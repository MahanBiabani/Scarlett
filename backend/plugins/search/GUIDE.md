# Web search plugin

Tools: `web_search`, `news_search`.

## Backend

- Uses `ddgs` (the package formerly known as `duckduckgo-search`) to query DuckDuckGo
  directly. No API key, no account, no paid tier - works on any plan.
- `ddgs` scrapes DuckDuckGo's public results pages rather than calling a licensed API,
  so results can occasionally be rate-limited or briefly empty. Each call retries up
  to 3 times with backoff before returning a clear failure message, instead of
  crashing the plugin.

## Usage notes

- Prefer `web_search` for general facts, docs, prices, anything "current." Prefer
  `news_search` when the user specifically wants recent/breaking news - it returns
  `source` and `date` per article, which `web_search` doesn't.
- `max_results` is optional (default 5, capped at 10) on both tools. Keep it low for
  voice/Live sessions so the model isn't reading through a wall of results.
- Neither tool requires confirmation - they're read-only and have no side effects.
- Results are not citation-formatted automatically (there's no `groundingMetadata`
  here, unlike Gemini's built-in `google_search`). If the user wants sources named in
  the answer, say so in the system prompt - the model needs to pull titles/URLs out
  of the tool's returned text itself.
- Quality is close to, but not identical to, Google's own search grounding. For
  production-grade reliability at scale, consider adding a second backend (e.g.
  Google Custom Search's 100/day free quota) as a fallback if `ddgs` starts failing
  often.
