import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
    X, RefreshCw, Search, Trash2, Brain, Sparkles, Clock, Download, AlertTriangle
} from 'lucide-react';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';

const KIND_STYLES = {
    fact: 'text-sky-300 border-sky-500/30 bg-sky-500/10',
    preference: 'text-amber-300 border-amber-500/30 bg-amber-500/10',
    task: 'text-emerald-300 border-emerald-500/30 bg-emerald-500/10',
};

const formatAge = (ts) => {
    if (!ts) return 'unknown';
    const days = Math.floor((Date.now() / 1000 - ts) / 86400);
    if (days <= 0) return 'today';
    if (days === 1) return 'yesterday';
    if (days < 30) return `${days}d ago`;
    if (days < 365) return `${Math.floor(days / 30)}mo ago`;
    return `${Math.floor(days / 365)}y ago`;
};

const MemoryWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const [tab, setTab] = useState('memories');
    const [stats, setStats] = useState(null);
    const [memories, setMemories] = useState([]);
    const [habits, setHabits] = useState([]);
    const [episodes, setEpisodes] = useState([]);
    const [query, setQuery] = useState('');
    const [searchResults, setSearchResults] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);

    const request = useCallback(async (path, options) => {
        const response = await fetch(`${BACKEND_URL}${path}`, options);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
    }, []);

    const refresh = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const [statsData, memoryData, habitData, episodeData] = await Promise.all([
                request('/api/memory/stats'),
                request('/api/memory/list?limit=100'),
                request('/api/memory/habits'),
                request('/api/memory/episodes?limit=10'),
            ]);
            setStats(statsData);
            setMemories(memoryData.memories || []);
            setHabits(habitData.habits || []);
            setEpisodes(episodeData.episodes || []);
        } catch (err) {
            setError(`Could not reach the memory service (${err.message}).`);
        } finally {
            setLoading(false);
        }
    }, [request]);

    useEffect(() => { refresh(); }, [refresh]);

    const runSearch = async (event) => {
        if (event) event.preventDefault();
        const text = query.trim();
        if (!text) { setSearchResults(null); return; }
        setLoading(true);
        setError(null);
        try {
            const result = await request(`/api/memory/search?q=${encodeURIComponent(text)}&limit=8`);
            setSearchResults(result.results || []);
            setTab('memories');
        } catch (err) {
            setError(`Search failed (${err.message}).`);
        } finally {
            setLoading(false);
        }
    };

    const deleteMemory = async (id) => {
        if (!window.confirm('Delete this memory permanently?')) return;
        try {
            await request('/api/memory/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ id }),
            });
            setMemories(prev => prev.filter(item => item.id !== id));
            setSearchResults(prev => (prev ? prev.filter(item => item.id !== id) : prev));
            setStats(prev => prev ? { ...prev, memories: Math.max(0, prev.memories - 1) } : prev);
        } catch (err) {
            setError(`Delete failed (${err.message}).`);
        }
    };

    const deleteHabit = async (id) => {
        if (!window.confirm('Forget this habit?')) return;
        try {
            await request('/api/memory/habits/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ id }),
            });
            setHabits(prev => prev.filter(item => item.id !== id));
        } catch (err) {
            setError(`Delete failed (${err.message}).`);
        }
    };

    const deleteEpisode = async (id) => {
        if (!window.confirm('Delete this session summary?')) return;
        try {
            await request('/api/memory/episodes/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ id }),
            });
            setEpisodes(prev => prev.filter(item => item.id !== id));
        } catch (err) {
            setError(`Delete failed (${err.message}).`);
        }
    };

    const exportMemory = async () => {
        try {
            const payload = await request('/api/memory/export');
            const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = `scarlett-memory-${new Date().toISOString().slice(0, 10)}.json`;
            anchor.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            setError(`Export failed (${err.message}).`);
        }
    };

    const wipeMemory = async () => {
        if (!window.confirm('Delete ALL memories, habits and session summaries? This cannot be undone.')) return;
        if (window.confirm('Really wipe everything? Prefer exporting first.')) {
            try {
                await request('/api/memory/wipe', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ confirm: 'WIPE' }),
                });
                setSearchResults(null);
                await refresh();
            } catch (err) {
                setError(`Wipe failed (${err.message}).`);
            }
        }
    };

    const shownMemories = useMemo(
        () => (searchResults !== null ? searchResults : memories),
        [searchResults, memories]
    );

    const tabs = [
        { id: 'memories', label: `Memories${stats ? ` (${stats.memories})` : ''}` },
        { id: 'habits', label: `Habits${stats ? ` (${stats.habits})` : ''}` },
        { id: 'sessions', label: `Sessions${stats ? ` (${stats.episodes})` : ''}` },
    ];

    return (
        <div
            id="memory"
            className={`absolute flex flex-col transition-all duration-200
                backdrop-blur-xl bg-black/50 border border-white/10 shadow-2xl overflow-hidden rounded-2xl select-none
                ${activeDragElement === 'memory' ? 'ring-2 ring-red-500/60' : ''}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: 'translate(-50%, -50%)',
                width: 460,
                maxHeight: 560,
                pointerEvents: 'auto',
                zIndex,
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'memory')}
                className="h-9 flex items-center justify-between px-3 border-b border-white/10 cursor-grab active:cursor-grabbing shrink-0"
            >
                <span className="text-xs font-bold tracking-widest text-red-400/80 flex items-center gap-2">
                    <Brain size={14} /> LONG-TERM MEMORY
                    {stats?.embeddings?.provider && (
                        <span className="text-[9px] font-normal text-emerald-400/70 border border-emerald-500/30 rounded px-1">
                            semantic
                        </span>
                    )}
                </span>
                <div className="flex items-center gap-1">
                    <button onClick={refresh} title="Refresh" className="p-1 text-gray-400 hover:text-red-400 rounded">
                        <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
                    </button>
                    <button onClick={exportMemory} title="Export JSON" className="p-1 text-gray-400 hover:text-red-400 rounded">
                        <Download size={13} />
                    </button>
                    <button onClick={wipeMemory} title="Wipe all memory" className="p-1 text-gray-500 hover:text-red-500 rounded">
                        <AlertTriangle size={13} />
                    </button>
                    <button onClick={onClose} className="p-1 text-gray-400 hover:text-red-400 rounded">
                        <X size={14} />
                    </button>
                </div>
            </div>

            <div className="px-3 pt-2 shrink-0">
                <form onSubmit={runSearch} className="flex items-center gap-2 bg-white/5 border border-white/10 rounded-lg px-2 py-1.5">
                    <Search size={13} className="text-red-400/70" />
                    <input
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="Search what Scarlett remembers..."
                        className="flex-1 bg-transparent text-xs text-red-100 placeholder-red-900/60 outline-none"
                    />
                    {searchResults !== null && (
                        <button
                            type="button"
                            onClick={() => { setSearchResults(null); setQuery(''); }}
                            className="text-[10px] text-red-500/70 hover:text-red-300"
                        >
                            clear
                        </button>
                    )}
                </form>

                <div className="flex gap-1 mt-2 border-b border-white/10">
                    {tabs.map(item => (
                        <button
                            key={item.id}
                            onClick={() => setTab(item.id)}
                            className={`px-3 py-1.5 text-[10px] tracking-wider uppercase rounded-t transition-colors
                                ${tab === item.id
                                    ? 'text-red-300 bg-red-500/10 border-b-2 border-red-500'
                                    : 'text-gray-500 hover:text-red-300'}`}
                        >
                            {item.label}
                        </button>
                    ))}
                </div>
            </div>

            {error && (
                <div className="mx-3 mt-2 text-[10px] text-red-400 bg-red-500/10 border border-red-500/20 rounded px-2 py-1">
                    {error}
                </div>
            )}

            <div className="flex-1 overflow-y-auto p-3 scrollbar-hide min-h-[180px]">
                {tab === 'memories' && (
                    <>
                        {searchResults !== null && (
                            <div className="mb-2 text-[10px] text-red-500/70">
                                {shownMemories.length} result{shownMemories.length === 1 ? '' : 's'} for "{query}"
                            </div>
                        )}
                        {shownMemories.length === 0 && !loading && (
                            <div className="flex flex-col items-center justify-center py-10 text-center opacity-60 gap-2">
                                <Sparkles size={20} className="text-red-500/50" />
                                <p className="text-xs">Nothing learned yet.</p>
                                <p className="text-[10px] text-gray-500">Talk to Scarlett - facts and habits appear here automatically.</p>
                            </div>
                        )}
                        {shownMemories.map(memory => (
                            <div key={memory.id} className="group mb-2 p-2.5 bg-white/5 rounded-lg border border-white/10 hover:border-red-500/30 transition-all">
                                <div className="flex items-start justify-between gap-2">
                                    <div className="flex-1">
                                        <div className="flex items-center gap-1.5 mb-1">
                                            <span className={`text-[9px] uppercase tracking-wider border rounded px-1 py-0.5 ${KIND_STYLES[memory.kind] || 'text-gray-300 border-gray-500/30 bg-gray-500/10'}`}>
                                                {memory.kind}
                                            </span>
                                            <span className="text-[9px] text-gray-500">{formatAge(memory.last_seen || memory.updated_at)}</span>
                                            {memory.score !== undefined && (
                                                <span className="text-[9px] text-emerald-400/70">match {memory.score.toFixed(2)}</span>
                                            )}
                                        </div>
                                        <p className="text-xs text-gray-200 leading-snug">{memory.text}</p>
                                        {memory.context && (
                                            <p className="text-[10px] text-gray-500 mt-1">{memory.context}</p>
                                        )}
                                    </div>
                                    <button
                                        onClick={() => deleteMemory(memory.id)}
                                        title="Delete memory"
                                        className="opacity-0 group-hover:opacity-100 p-1 text-gray-600 hover:text-red-400 transition-opacity"
                                    >
                                        <Trash2 size={12} />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </>
                )}

                {tab === 'habits' && (
                    <>
                        {habits.length === 0 && !loading && (
                            <div className="flex flex-col items-center justify-center py-10 text-center opacity-60 gap-2">
                                <Clock size={20} className="text-red-500/50" />
                                <p className="text-xs">No habits learned yet.</p>
                                <p className="text-[10px] text-gray-500">Repeated routines are detected automatically over time.</p>
                            </div>
                        )}
                        {habits.map(habit => (
                            <div key={habit.id} className="group mb-2 p-2.5 bg-white/5 rounded-lg border border-white/10">
                                <div className="flex items-start justify-between gap-2">
                                    <div>
                                        <p className="text-xs text-gray-200">{habit.action}</p>
                                        <p className="text-[10px] text-gray-500 mt-1">
                                            {habit.trigger} · seen {habit.evidence}x · confidence {habit.confidence.toFixed(2)}
                                        </p>
                                    </div>
                                    <button
                                        onClick={() => deleteHabit(habit.id)}
                                        className="opacity-0 group-hover:opacity-100 p-1 text-gray-600 hover:text-red-400"
                                    >
                                        <Trash2 size={12} />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </>
                )}

                {tab === 'sessions' && (
                    <>
                        {episodes.length === 0 && !loading && (
                            <div className="flex flex-col items-center justify-center py-10 text-center opacity-60 gap-2">
                                <Sparkles size={20} className="text-red-500/50" />
                                <p className="text-xs">No session summaries yet.</p>
                                <p className="text-[10px] text-gray-500">A summary is created every few turns of conversation.</p>
                            </div>
                        )}
                        {episodes.map(episode => (
                            <div key={episode.id} className="group mb-2 p-2.5 bg-white/5 rounded-lg border border-white/10">
                                <div className="flex items-start justify-between gap-2">
                                    <div>
                                        <div className="flex items-center gap-2 mb-1">
                                            <span className="text-[9px] text-gray-500">{formatAge(episode.created_at)}</span>
                                            {episode.project && <span className="text-[9px] text-red-500/60">{episode.project}</span>}
                                        </div>
                                        <p className="text-xs text-gray-200 leading-snug">{episode.summary}</p>
                                    </div>
                                    <button
                                        onClick={() => deleteEpisode(episode.id)}
                                        className="opacity-0 group-hover:opacity-100 p-1 text-gray-600 hover:text-red-400"
                                    >
                                        <Trash2 size={12} />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </>
                )}
            </div>

            <div className="px-3 py-1.5 border-t border-white/10 flex items-center justify-between text-[9px] text-gray-600 shrink-0">
                <span>
                    {stats ? `${stats.memories} memories · ${stats.habits} habits · ${stats.events} signals` : 'loading...'}
                </span>
                <span>{stats?.db_bytes ? `${(stats.db_bytes / 1024).toFixed(0)} KB` : ''}</span>
            </div>
        </div>
    );
};

MemoryWindow.pluginMeta = {
    label: 'Memory',
    icon: Brain,
};

export default MemoryWindow;
