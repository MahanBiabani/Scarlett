from plugins.base import tool, ui_action, lazy_singleton
from .plugin import MusicAgent

get_agent = lazy_singleton(lambda sio=None: MusicAgent(sio))


# =============================================================================
# UI Actions  (Socket.IO events from the frontend)
# =============================================================================

@ui_action("open_music_window")
async def ui_open_music_window(sio, sid, data):
    await sio.emit("open_music_window", room=sid)


@ui_action("music_state_request")
async def ui_music_state_request(sio, sid, data):
    agent = get_agent(sio=sio)
    await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_play")
async def ui_music_play(sio, sid, data):
    agent = get_agent(sio=sio)
    agent.unpause()
    await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_pause")
async def ui_music_pause(sio, sid, data):
    agent = get_agent(sio=sio)
    agent.pause()
    await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_next")
async def ui_music_next(sio, sid, data):
    agent = get_agent(sio=sio)
    agent.current_metadata = agent.next_track()
    if agent.current_metadata:
        await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_prev")
async def ui_music_prev(sio, sid, data):
    agent = get_agent(sio=sio)
    agent.current_metadata = agent.prev_track()
    if agent.current_metadata:
        await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_seek")
async def ui_music_seek(sio, sid, data):
    agent = get_agent(sio=sio)
    if data and "position" in data:
        agent.seek(int(data["position"]))
        await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_volume")
async def ui_music_volume(sio, sid, data):
    agent = get_agent(sio=sio)
    if data and "volume" in data:
        agent.set_volume(int(data["volume"]))
        await sio.emit("music_state", agent.get_current_state(), room=sid)


@ui_action("music_stop")
async def ui_music_stop(sio, sid, data):
    agent = get_agent(sio=sio)
    agent.stop()
    await sio.emit(
        "music_state",
        {
            "title":     "No Track Selected",
            "artist":    "Unknown Artist",
            "duration":  0,
            "thumb":     None,
            "position":  0,
            "isPlaying": False,
            "volume":    agent.player.audio_get_volume(),
        },
        room=sid,
    )


# =============================================================================
# Gemini Tools
# =============================================================================

@tool(
    name="search_songs_music",
    description=(
        "Search for individual songs/tracks on the Navidrome music server. "
        "Use this when the user wants to find a specific song by name or partial name. "
        "Returns a list of matching songs with their IDs, titles, artists, and albums."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "query": {
                "type": "STRING",
                "description": "The search query — song name, partial title, or artist name.",
            }
        },
        "required": ["query"],
    },
)
async def search_songs_music(ctx, fc):
    return await get_agent(sio=ctx.sio).handle_function_call(fc)


@tool(
    name="search_albums_music",
    description=(
        "Search for albums on the Navidrome music server. "
        "Use this when the user wants to find an album by name or artist. "
        "Returns a list of matching albums with their IDs, names, artists, and track counts."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "query": {
                "type": "STRING",
                "description": "The search query — album name or artist name.",
            }
        },
        "required": ["query"],
    },
)
async def search_albums_music(ctx, fc):
    return await get_agent(sio=ctx.sio).handle_function_call(fc)


@tool(
    name="play_song_music",
    description=(
        "Play a specific song by its Navidrome song ID (obtained from search_songs_music). "
        "Streams the audio directly from Navidrome."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "song_id": {
                "type": "STRING",
                "description": "The Navidrome song ID from search_songs_music results.",
            }
        },
        "required": ["song_id"],
    },
)
async def play_song_music(ctx, fc):
    ctx.emit("open_music_window")
    return await get_agent(sio=ctx.sio).handle_function_call(fc)


@tool(
    name="play_album_music",
    description=(
        "Play a full album by its Navidrome album ID (obtained from search_albums_music). "
        "Loads all tracks as a playlist and starts from the first one."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "album_id": {
                "type": "STRING",
                "description": "The Navidrome album ID from search_albums_music results.",
            }
        },
        "required": ["album_id"],
    },
)
async def play_album_music(ctx, fc):
    ctx.emit("open_music_window")
    return await get_agent(sio=ctx.sio).handle_function_call(fc)


@tool(
    name="control_music",
    description="Controls music playback (pause, unpause, next track, previous track).",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "The action to perform: 'pause', 'unpause', 'next', or 'previous'.",
            }
        },
        "required": ["action"],
    },
)
async def control_music(ctx, fc):
    return await get_agent(sio=ctx.sio).handle_function_call(fc)