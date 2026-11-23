# Music Plugin (Navidrome)

Streams music from a running **Navidrome** server via the Subsonic REST API.

## Environment variables (backend/.env)

```
NAVIDROME_URL=http://localhost:4533
NAVIDROME_USER=your_username
NAVIDROME_PASS=your_password
```

## Tools

| Tool | When to use |
|---|---|
| `search_songs_music` | User wants a specific song by name |
| `search_albums_music` | User wants an album by name or artist |
| `play_song_music` | Play one song — pass the `id` from search results |
| `play_album_music` | Play a full album — pass the `id` from search results |
| `control_music` | Pause / unpause / next / previous |

## Typical flow

1. User: *" Play Eminem"*
2. Call `search_songs_music` **and/or** `search_albums_music` with query `"Eminem"`.
3. Pick the best match and call `play_song_music` or `play_album_music` with its `id`.
4. Never ask the user to provide an ID — always search first.

## Notes

- `control_music` actions: `"pause"`, `"unpause"`, `"next"`, `"previous"`.
- The frontend receives `music_state` and `music_tick` Socket.IO events automatically.
- Cover art is served directly from Navidrome — no local file access needed.