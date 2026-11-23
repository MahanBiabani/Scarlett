import vlc
import asyncio
import os
import hashlib
import time
import requests

class MusicAgent:

    _instance = None

    def __new__(cls, sio=None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, sio=None):
        if self._initialized:
            if sio and not self.sio:
                self.sio = sio
            return

        self._initialized = True

        # ── Navidrome / Subsonic connection ──────────────────────────────────
        self.base_url  = (os.getenv("NAVIDROME_URL") or "http://localhost:4533").rstrip("/")
        self._nd_user  = os.getenv("NAVIDROME_USER", "")
        self._nd_pass  = os.getenv("NAVIDROME_PASS", "")

        # ── VLC ──────────────────────────────────────────────────────────────
        self.sio     = sio
        self.instance = vlc.Instance()
        self.player   = self.instance.media_player_new()

        # ── Playlist state ───────────────────────────────────────────────────
        self.playlist: list[dict] = []   # list of song dicts from Navidrome
        self.current_index: int   = -1
        self.current_metadata: dict | None = None

        # ── Volume ───────────────────────────────────────────────────────────
        self.volume = 80
        self.player.audio_set_volume(self.volume)

        # ── Seek cooldown ────────────────────────────────────────────────────
        self._last_seek_time   = 0
        self._last_seek_target = 0

        # ── Background tick task ─────────────────────────────────────────────
        self._tick_task = None

    # =========================================================================
    # Subsonic auth helpers
    # =========================================================================

    def _auth_params(self) -> dict:
        """
        Subsonic token-based auth (v1.13+):
          salt  = random string
          token = md5(password + salt)
        """
        salt  = os.urandom(8).hex()
        token = hashlib.md5((self._nd_pass + salt).encode()).hexdigest()
        return {
            "u": self._nd_user,
            "t": token,
            "s": salt,
            "v": "1.16.1",
            "c": "scarlett",
            "f": "json",
        }

    def _get(self, endpoint: str, **extra_params) -> dict:
        """Synchronous GET to the Subsonic REST API. Returns the inner response object."""
        params = {**self._auth_params(), **extra_params}
        url    = f"{self.base_url}/rest/{endpoint}.view"
        resp   = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        body = resp.json()["subsonic-response"]
        if body["status"] != "ok":
            raise RuntimeError(f"Navidrome error on {endpoint}: {body.get('error', body)}")
        return body

    def stream_url(self, song_id: str) -> str:
        """Build a direct stream URL (VLC opens this directly)."""
        import urllib.parse
        params = {**self._auth_params(), "id": song_id}
        return f"{self.base_url}/rest/stream.view?" + urllib.parse.urlencode(params)

    def cover_art_url(self, cover_id: str) -> str:
        import urllib.parse
        params = {**self._auth_params(), "id": cover_id, "size": 300}
        return f"{self.base_url}/rest/getCoverArt.view?" + urllib.parse.urlencode(params)

    # =========================================================================
    # Search
    # =========================================================================

    async def search_songs(self, fc) -> str:
        query = fc.args["query"]
        try:
            body  = self._get("search3", query=query, songCount=10, albumCount=0, artistCount=0)
            songs = body.get("searchResult3", {}).get("song", [])
            if not songs:
                return f"No songs found for '{query}'."
            results = [
                {
                    "id":     s["id"],
                    "title":  s.get("title", "Unknown"),
                    "artist": s.get("artist", "Unknown"),
                    "album":  s.get("album", ""),
                    "duration": s.get("duration", 0),
                }
                for s in songs
            ]
            return str(results)
        except Exception as e:
            return f"Error searching songs: {e}"

    async def search_albums(self, fc) -> str:
        query = fc.args["query"]
        try:
            body   = self._get("search3", query=query, songCount=0, albumCount=10, artistCount=0)
            albums = body.get("searchResult3", {}).get("album", [])
            if not albums:
                return f"No albums found for '{query}'."
            results = [
                {
                    "id":     a["id"],
                    "name":   a.get("name", "Unknown"),
                    "artist": a.get("artist", "Unknown"),
                    "songCount": a.get("songCount", 0),
                }
                for a in albums
            ]
            return str(results)
        except Exception as e:
            return f"Error searching albums: {e}"

    # =========================================================================
    # Metadata helper (builds current_metadata from a Navidrome song dict)
    # =========================================================================

    def _song_to_metadata(self, song: dict) -> dict:
        cover_id = song.get("coverArt")
        return {
            "title":    song.get("title", "Unknown"),
            "artist":   song.get("artist", "Unknown"),
            "album":    song.get("album", ""),
            "duration": song.get("duration", 0),
            "thumb":    self.cover_art_url(cover_id) if cover_id else None,
        }

    # =========================================================================
    # Playback
    # =========================================================================

    async def play_song(self, fc) -> str:
        """Play a single song by its Navidrome song ID."""
        song_id = fc.args["song_id"]
        try:
            # Fetch song detail so we have metadata
            body = self._get("getSong", id=song_id)
            song = body["song"]

            self.playlist      = [song]
            self.current_index = 0
            self.current_metadata = self._song_to_metadata(song)

            await self._start_playback(self.stream_url(song_id))
            return f"Now playing: {self.current_metadata['title']} by {self.current_metadata['artist']}"
        except Exception as e:
            return f"Error playing song: {e}"

    async def play_album(self, fc) -> str:
        """Load all tracks of an album and start from the first one."""
        album_id = fc.args["album_id"]
        try:
            body  = self._get("getAlbum", id=album_id)
            album = body["album"]
            songs = album.get("song", [])
            if not songs:
                return "Album has no tracks."

            self.playlist      = songs
            self.current_index = 0
            song               = songs[0]
            self.current_metadata = self._song_to_metadata(song)

            await self._start_playback(self.stream_url(song["id"]))
            return (
                f"Playing album '{album.get('name', album_id)}' "
                f"({len(songs)} tracks). First: {self.current_metadata['title']}"
            )
        except Exception as e:
            return f"Error playing album: {e}"

    async def _start_playback(self, url: str):
        """Point VLC at a URL and start playing, then wait until it's really going."""
        media = self.instance.media_new(url)
        self.player.set_media(media)
        self.player.play()
        self.player.audio_set_volume(self.volume)

        await self._wait_until_ready()

        if self.sio:
            await self.sio.emit("music_state", self.get_current_state())

        # (Re)start the tick task
        if self._tick_task is None or self._tick_task.done():
            self._tick_task = asyncio.create_task(self._tick_stream())

    async def _wait_until_ready(self, timeout: float = 5.0):
        start = time.time()
        while time.time() - start < timeout:
            state = self.player.get_state()
            if state == vlc.State.Playing and self.player.get_length() > 0:
                return
            if state in (vlc.State.Error, vlc.State.Ended):
                return
            await asyncio.sleep(0.05)

    # =========================================================================
    # Tick / position stream
    # =========================================================================

    async def _tick_stream(self):
        while True:
            try:
                if self.player and self.player.get_length() > 0:
                    if time.time() - self._last_seek_time < 0.8:
                        position = self._last_seek_target
                    else:
                        position = self.player.get_time() // 1000

                    duration = self.player.get_length() // 1000

                    if self.sio:
                        await self.sio.emit(
                            "music_tick",
                            {
                                "position":  position,
                                "duration":  duration,
                                "isPlaying": self.player.get_state() == vlc.State.Playing,
                            },
                        )

                await asyncio.sleep(0.25)

            except asyncio.CancelledError:
                break
            except Exception as e:
                print("[MusicAgent tick error]", e)
                await asyncio.sleep(1)

    # =========================================================================
    # State
    # =========================================================================

    def get_current_state(self) -> dict:
        try:
            if time.time() - self._last_seek_time < 0.8:
                position = self._last_seek_target
            else:
                length = self.player.get_length()
                position = int(self.player.get_time() / 1000) if length > 0 else 0
        except Exception:
            position = 0

        return {
            **(self.current_metadata or {
                "title":    "No Track Selected",
                "artist":   "Unknown Artist",
                "duration": 0,
                "thumb":    None,
            }),
            "position":  position,
            "isPlaying": self.player.get_state() == vlc.State.Playing,
            "volume":    self.player.audio_get_volume(),
        }

    # =========================================================================
    # Playlist navigation
    # =========================================================================

    def _load_track(self, index: int) -> dict | None:
        if not self.playlist:
            return None
        self.current_index = index % len(self.playlist)
        song = self.playlist[self.current_index]
        self.current_metadata = self._song_to_metadata(song)
        url   = self.stream_url(song["id"])
        media = self.instance.media_new(url)
        self.player.set_media(media)
        self.player.play()
        self.player.audio_set_volume(self.volume)
        return self.current_metadata

    def next_track(self) -> dict | None:
        return self._load_track(self.current_index + 1)

    def prev_track(self) -> dict | None:
        return self._load_track(self.current_index - 1)

    # =========================================================================
    # Basic controls
    # =========================================================================

    def pause(self):
        self.player.set_pause(1)

    def unpause(self):
        self.player.set_pause(0)

    def stop(self):
        if self._tick_task:
            self._tick_task.cancel()
            self._tick_task = None
        self.player.stop()
        self.playlist      = []
        self.current_index = -1
        self.current_metadata = None

    def seek(self, position_seconds: int):
        if self.player.get_length() > 0:
            self.player.set_time(position_seconds * 1000)
            self._last_seek_time   = time.time()
            self._last_seek_target = position_seconds
        if self.sio:
            asyncio.create_task(self.sio.emit("music_state", self.get_current_state()))

    def set_volume(self, volume: int):
        self.volume = max(0, min(100, volume))
        self.player.audio_set_volume(self.volume)

    # =========================================================================
    # Control dispatcher (for control_music tool)
    # =========================================================================

    async def handle_control_music(self, fc) -> str:
        action = fc.args["action"]

        async def _emit_state():
            if self.sio:
                await self.sio.emit("music_state", self.get_current_state())

        if action == "pause":
            self.pause()
            await _emit_state()
            return "Music paused."

        elif action == "unpause":
            self.unpause()
            await _emit_state()
            return "Music resumed."

        elif action == "next":
            self.current_metadata = self.next_track()
            await asyncio.sleep(0.15)
            await _emit_state()
            return "Playing next track."

        elif action == "previous":
            self.current_metadata = self.prev_track()
            await asyncio.sleep(0.15)
            await _emit_state()
            return "Playing previous track."

        return f"Unknown action: {action}"

    # =========================================================================
    # Main dispatcher
    # =========================================================================

    async def handle_function_call(self, fc):
        func_map = {
            "search_songs_music":  self.search_songs,
            "search_albums_music": self.search_albums,
            "play_song_music":     self.play_song,
            "play_album_music":    self.play_album,
            "control_music":       self.handle_control_music,
        }
        func = func_map.get(fc.name)
        if not func:
            return f"Unknown function: {fc.name}"
        return await func(fc)