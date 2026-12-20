import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
    X, RefreshCw, Search, Trash2, Brain, Sparkles, Clock, Download, AlertTriangle
} from 'lucide-react';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';

const KIND_CLASSES = {
    fact: 'tag-fact',
    preference: 'tag-preference',
    task: 'tag-task',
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
            className={`win mem${activeDragElement === 'memory' ? ' is-dragging' : ''}`}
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
                className="win-head"
            >
                <span className="win-title">
                    <Brain size={14} />
                    Long-term memory
                    {stats?.embeddings?.provider && (
                        <span className="tag">semantic search</span>
                    )}
                </span>
                <div className="win-actions">
                    <button onClick={refresh} title="Refresh" aria-label="Refresh" className="icon-btn">
                        <RefreshCw size={14} className={loading ? 'is-spinning' : ''} />
                    </button>
                    <button onClick={exportMemory} title="Export as JSON" aria-label="Export as JSON" className="icon-btn">
                        <Download size={14} />
                    </button>
                    <button onClick={wipeMemory} title="Wipe all memory" aria-label="Wipe all memory" className="icon-btn icon-btn-danger">
                        <AlertTriangle size={14} />
                    </button>
                    <button onClick={onClose} className="icon-btn" aria-label="Close">
                        <X size={16} />
                    </button>
                </div>
            </div>

            <div className="mem-top">
                <form onSubmit={runSearch} className="mem-search">
                    <Search size={14} />
                    <input
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="Search what Scarlett remembers"
                        dir="auto"
                        aria-label="Search memories"
                    />
                    {searchResults !== null && (
                        <button
                            type="button"
                            onClick={() => { setSearchResults(null); setQuery(''); }}
                            className="btn-quiet btn-sm"
                        >
                            Clear
                        </button>
                    )}
                </form>

                <div className="mem-tabs" role="tablist">
                    {tabs.map(item => (
                        <button
                            key={item.id}
                            onClick={() => setTab(item.id)}
                            role="tab"
                            aria-selected={tab === item.id}
                            className={`mem-tab${tab === item.id ? ' is-active' : ''}`}
                        >
                            {item.label}
                        </button>
                    ))}
                </div>
            </div>

            {error && (
                <div className="notice notice-error mem-error">
                    {error}
                </div>
            )}

            <div className="mem-list">
                {tab === 'memories' && (
                    <>
                        {searchResults !== null && (
                            <div className="mem-count">
                                {shownMemories.length} result{shownMemories.length === 1 ? '' : 's'} for “{query}”
                            </div>
                        )}
                        {shownMemories.length === 0 && !loading && (
                            <div className="empty">
                                <Sparkles size={20} />
                                <p>Nothing learned yet. Talk to Scarlett and facts will show up here.</p>
                            </div>
                        )}
                        {shownMemories.map(memory => (
                            <div key={memory.id} className="mem-item">
                                <div className="mem-item-main">
                                    <div className="mem-item-meta">
                                        <span className={`tag ${KIND_CLASSES[memory.kind] || ''}`}>
                                            {memory.kind}
                                        </span>
                                        <span>{formatAge(memory.last_seen || memory.updated_at)}</span>
                                        {memory.score !== undefined && (
                                            <span>match {memory.score.toFixed(2)}</span>
                                        )}
                                    </div>
                                    <p className="mem-item-text" dir="auto">{memory.text}</p>
                                    {memory.context && (
                                        <p className="mem-item-context" dir="auto">{memory.context}</p>
                                    )}
                                </div>
                                <button
                                    onClick={() => deleteMemory(memory.id)}
                                    title="Delete memory"
                                    aria-label="Delete memory"
                                    className="icon-btn mem-delete"
                                >
                                    <Trash2 size={14} />
                                </button>
                            </div>
                        ))}
                    </>
                )}

                {tab === 'habits' && (
                    <>
                        {habits.length === 0 && !loading && (
                            <div className="empty">
                                <Clock size={20} />
                                <p>No habits yet. Repeated routines are picked up over time.</p>
                            </div>
                        )}
                        {habits.map(habit => (
                            <div key={habit.id} className="mem-item">
                                <div className="mem-item-main">
                                    <p className="mem-item-text" dir="auto">{habit.action}</p>
                                    <p className="mem-item-context">
                                        {habit.trigger} · seen {habit.evidence}x · confidence {habit.confidence.toFixed(2)}
                                    </p>
                                </div>
                                <button
                                    onClick={() => deleteHabit(habit.id)}
                                    title="Forget habit"
                                    aria-label="Forget habit"
                                    className="icon-btn mem-delete"
                                >
                                    <Trash2 size={14} />
                                </button>
                            </div>
                        ))}
                    </>
                )}

                {tab === 'sessions' && (
                    <>
                        {episodes.length === 0 && !loading && (
                            <div className="empty">
                                <Sparkles size={20} />
                                <p>No session summaries yet. One is written every few turns.</p>
                            </div>
                        )}
                        {episodes.map(episode => (
                            <div key={episode.id} className="mem-item">
                                <div className="mem-item-main">
                                    <div className="mem-item-meta">
                                        <span>{formatAge(episode.created_at)}</span>
                                        {episode.project && <span>{episode.project}</span>}
                                    </div>
                                    <p className="mem-item-text" dir="auto">{episode.summary}</p>
                                </div>
                                <button
                                    onClick={() => deleteEpisode(episode.id)}
                                    title="Delete summary"
                                    aria-label="Delete summary"
                                    className="icon-btn mem-delete"
                                >
                                    <Trash2 size={14} />
                                </button>
                            </div>
                        ))}
                    </>
                )}
            </div>

            <div className="mem-foot">
                <span>
                    {stats ? `${stats.memories} memories · ${stats.habits} habits · ${stats.events} signals` : 'Loading…'}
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
