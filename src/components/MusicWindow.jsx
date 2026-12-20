import React, { useEffect, useState } from "react";
import { X, Music, Disc3, Play, Pause, SkipBack, SkipForward, Volume2 } from "lucide-react";

const formatTime = (seconds = 0) => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, "0")}`;
};

const MusicWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40
}) => {
    const [track, setTrack] = useState({
        title: "No Track Selected",
        artist: "Unknown Artist",
        album: "",
        thumb: null
    });
    const [thumbError, setThumbError] = useState(false);

    const [isPlaying, setIsPlaying] = useState(false);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);
    const [volume, setVolume] = useState(80);
    const [isSeeking, setIsSeeking] = useState(false);
    const [localTime, setLocalTime] = useState(0);

    useEffect(() => {
        if (!socket) return;

        const handleMusicState = (data) => {
            if (!data) return;

            setThumbError(false);
            setTrack({
                title: data.title || "No Track Selected",
                artist: data.artist || "Unknown Artist",
                album: data.album || "",
                thumb: data.thumb
            });

            setIsPlaying(!!data.isPlaying);
            setDuration(data.duration || 0);
            setCurrentTime(data.position || 0);

            if (!isSeeking) {
                setLocalTime(data.position || 0);
            }

            if (typeof data.volume === "number") {
                setVolume(data.volume);
            }
        };

        const handleTick = (data) => {
            if (!data || isSeeking) return;

            setCurrentTime(data.position);
            setDuration(data.duration);
            setLocalTime(data.position);
        };

        socket.on("music_state", handleMusicState);
        socket.on("music_tick", handleTick);

        socket.emit("music_state_request");

        return () => {
            socket.off("music_state", handleMusicState);
            socket.off("music_tick", handleTick);
        };
    }, [socket, isSeeking]);

    const playPause = () => {
        socket?.emit(isPlaying ? "music_pause" : "music_play");
    };

    const next = () => {
        socket?.emit("music_next");
    };

    const prev = () => {
        socket?.emit("music_prev");
    };

    const stop = () => {
        socket?.emit("music_stop");
        onClose?.();
    };

    const seek = (value) => {
        setLocalTime(value);
        setIsSeeking(true);
    };

    const commitSeek = (value) => {
        socket.emit("music_seek", { position: value });

        setTimeout(() => {
            setIsSeeking(false);
        }, 800);
    };

    const changeVolume = (value) => {
        setVolume(value);
        socket?.emit("music_volume", { volume: value });
    };

    return (
        <div
            id="music"
            className={`win music${activeDragElement === "music" ? " is-dragging" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                width: 320,
                height: 430,
                transform: "translate(-50%, -50%)",
                pointerEvents: 'auto',
                zIndex: zIndex
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'music')}
                className="win-head"
            >
                <span className="win-title">
                    <Music size={14} />
                    Music
                </span>

                <button onClick={stop} className="icon-btn" aria-label="Stop and close">
                    <X size={16} />
                </button>
            </div>

            <div className="music-body">
                <div className="music-cover">
                    {track.thumb && !thumbError ? (
                        <img
                            src={track.thumb}
                            alt={track.title}
                            onError={() => setThumbError(true)}
                        />
                    ) : (
                        <div className="music-cover-empty">
                            <Disc3 size={72} />
                        </div>
                    )}
                </div>

                <div className="music-info">
                    <div className="music-title" title={track.title} dir="auto">{track.title}</div>
                    <div className="music-artist" dir="auto">
                        {track.artist}{track.album ? ` — ${track.album}` : ""}
                    </div>
                </div>

                <div className="music-seek">
                    <span className="music-time">{formatTime(currentTime)}</span>
                    <input
                        type="range"
                        min={0}
                        max={duration || 100}
                        value={localTime}
                        onMouseDown={() => setIsSeeking(true)}
                        onChange={(e) => seek(Number(e.target.value))}
                        onMouseUp={(e) => commitSeek(Number(e.target.value))}
                        className="range"
                        aria-label="Seek"
                    />
                    <span className="music-time">{formatTime(duration)}</span>
                </div>

                <div className="music-controls">
                    <button onClick={prev} className="icon-btn icon-btn-lg" aria-label="Previous track">
                        <SkipBack size={20} />
                    </button>

                    <button
                        onClick={playPause}
                        className="music-play"
                        aria-label={isPlaying ? "Pause" : "Play"}
                    >
                        {isPlaying ? <Pause size={22} /> : <Play size={22} />}
                    </button>

                    <button onClick={next} className="icon-btn icon-btn-lg" aria-label="Next track">
                        <SkipForward size={20} />
                    </button>
                </div>

                <div className="music-volume">
                    <Volume2 size={16} />
                    <input
                        type="range"
                        min={0}
                        max={100}
                        value={volume}
                        onChange={(e) => changeVolume(Number(e.target.value))}
                        className="range"
                        aria-label="Volume"
                    />
                </div>
            </div>
        </div>
    );
};

export default MusicWindow;
