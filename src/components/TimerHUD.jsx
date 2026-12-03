import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { X, Plus, Timer as TimerIcon, Bell, WifiOff, Play, Check } from 'lucide-react';

const PRESETS = [
    { label: '1m', seconds: 60 },
    { label: '3m', seconds: 180 },
    { label: '5m', seconds: 300 },
    { label: '10m', seconds: 600 },
    { label: '15m', seconds: 900 },
    { label: '25m', seconds: 1500 },
    { label: '45m', seconds: 2700 },
    { label: '1h', seconds: 3600 },
];

const pad = (value) => String(value).padStart(2, '0');

const formatClock = (remaining) => {
    if (remaining <= 0) return '00:00';
    const tenths = remaining < 10;
    const total = tenths ? Math.ceil(remaining * 10) / 10 : Math.ceil(remaining);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = Math.floor(total % 60);
    const base = hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
    return tenths ? `${base}.${Math.floor((total * 10) % 10)}` : base;
};

const TimerChip = ({ timer, now, onCancel }) => {
    const remaining = Math.max(0, timer.ends_at - now / 1000);
    const duration = Math.max(1, timer.duration || remaining);
    const progress = Math.min(1, Math.max(0, 1 - remaining / duration));
    const urgent = remaining <= 10;
    const warning = remaining <= Math.max(30, duration * 0.2);
    const accent = urgent ? 'bg-red-400' : warning ? 'bg-orange-400' : 'bg-amber-300';

    return (
        <motion.div
            layout
            initial={{ opacity: 0, width: 0, scale: 0.9 }}
            animate={{ opacity: 1, width: 'auto', scale: 1 }}
            exit={{ opacity: 0, width: 0, scale: 0.9 }}
            transition={{ type: 'spring', stiffness: 420, damping: 34 }}
            className={`group/chip relative flex items-center gap-2 rounded-full pl-2.5 pr-1 py-1 overflow-hidden
                ${urgent ? 'bg-red-500/10' : 'hover:bg-white/[0.06]'} transition-colors`}
        >
            <span className="relative flex h-1.5 w-1.5 shrink-0">
                {urgent && <span className="absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-70 animate-ping" />}
                <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${accent}`} />
            </span>

            <div className="min-w-0">
                <div className="flex items-baseline gap-2">
                    <span className="max-w-[92px] truncate text-[10px] uppercase tracking-wider text-white/55">
                        {timer.label}
                    </span>
                    <span
                        className={`font-mono tabular-nums text-[13px] leading-none ${urgent ? 'text-red-300' : 'text-white/90'}`}
                    >
                        {formatClock(remaining)}
                    </span>
                </div>
                <div className="mt-1 h-[2px] w-full min-w-[54px] overflow-hidden rounded-full bg-white/10">
                    <div
                        className={`h-full rounded-full transition-all duration-200 ${accent}`}
                        style={{ width: `${(1 - progress) * 100}%` }}
                    />
                </div>
            </div>

            <button
                onClick={() => onCancel(timer.id)}
                title="Cancel timer"
                className="ml-0.5 p-0.5 rounded-full text-white/20 opacity-0 group-hover/chip:opacity-100
                    hover:text-red-400 hover:bg-red-500/15 transition-all"
            >
                <X size={11} />
            </button>
        </motion.div>
    );
};

const TimerHUD = ({ socket }) => {
    const [timers, setTimers] = useState([]);
    const [now, setNow] = useState(Date.now());
    const [active, setActive] = useState(true);
    const [composerOpen, setComposerOpen] = useState(false);
    const [label, setLabel] = useState('');
    const [minutes, setMinutes] = useState('');
    const [seconds, setSeconds] = useState('');
    const [error, setError] = useState(null);
    const [finished, setFinished] = useState([]);
    const [pulse, setPulse] = useState(false);

    const containerRef = useRef(null);
    const composerRef = useRef(null);

    const requestState = useCallback(() => {
        if (!socket) return;
        socket.emit('plugin_action', {
            plugin: 'timer',
            action: 'timer_state_request',
            payload: {},
        });
    }, [socket]);

    useEffect(() => {
        if (!socket) return;

        const onState = (data) => {
            setTimers(data?.timers || []);
            if (typeof data?.active === 'boolean') setActive(data.active);
        };
        const onUpdate = (data) => setTimers(data?.timers || []);
        const onFinished = (data) => {
            setFinished((previous) => [...previous, { ...data, at: Date.now() }]);
        };
        const onError = (data) => {
            setError(data?.message || 'Something went wrong.');
            setTimeout(() => setError(null), 3200);
        };
        const onStatus = (data) => {
            if (data?.msg === 'Scarlett Started') setActive(true);
            if (data?.msg === 'Scarlett Stopped') setActive(false);
        };
        const onConnect = () => {
            requestState();
        };

        socket.on('timer_state', onState);
        socket.on('timer_update', onUpdate);
        socket.on('timer_finished', onFinished);
        socket.on('timer_error', onError);
        socket.on('status', onStatus);
        socket.on('connect', onConnect);

        if (socket.connected) requestState();

        return () => {
            socket.off('timer_state', onState);
            socket.off('timer_update', onUpdate);
            socket.off('timer_finished', onFinished);
            socket.off('timer_error', onError);
            socket.off('status', onStatus);
            socket.off('connect', onConnect);
        };
    }, [socket, requestState]);

    useEffect(() => {
        if (timers.length === 0) return;
        setNow(Date.now());
        const interval = setInterval(() => setNow(Date.now()), 100);
        return () => clearInterval(interval);
    }, [timers.length]);

    useEffect(() => {
        if (finished.length === 0) return;
        const timer = setTimeout(() => setFinished((previous) => previous.slice(1)), 6000);
        return () => clearTimeout(timer);
    }, [finished]);

    useEffect(() => {
        if (!composerOpen) return;
        const onPointerDown = (event) => {
            if (containerRef.current && !containerRef.current.contains(event.target)) {
                setComposerOpen(false);
            }
        };
        const onKeyDown = (event) => {
            if (event.key === 'Escape') setComposerOpen(false);
        };
        document.addEventListener('mousedown', onPointerDown);
        document.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('mousedown', onPointerDown);
            document.removeEventListener('keydown', onKeyDown);
        };
    }, [composerOpen]);

    const totalSeconds = useMemo(() => {
        const mins = parseInt(minutes, 10);
        const secs = parseInt(seconds, 10);
        return (Number.isFinite(mins) ? mins * 60 : 0) + (Number.isFinite(secs) ? secs : 0);
    }, [minutes, seconds]);

    const createTimer = (secs) => {
        const value = secs ?? totalSeconds;
        if (!socket || !value || value <= 0) return;

        socket.emit('plugin_action', {
            plugin: 'timer',
            action: 'timer_create',
            payload: { seconds: value, label: label.trim() || 'Timer' },
        });

        setLabel('');
        setMinutes('');
        setSeconds('');
        setPulse(true);
        setTimeout(() => setPulse(false), 700);
        setComposerOpen(false);
    };

    const cancelTimer = (id) => {
        if (!socket) return;
        socket.emit('plugin_action', { plugin: 'timer', action: 'timer_cancel', payload: { id } });
    };

    const onKeyDown = (event) => {
        if (event.key === 'Enter') createTimer();
    };

    const hasTimers = timers.length > 0;

    return (
        <div
            ref={containerRef}
            className="fixed top-[46px] left-1/2 -translate-x-1/2 z-[60] flex flex-col items-center gap-2 pointer-events-none"
        >
            <AnimatePresence initial={false}>
                {(hasTimers || composerOpen) && (
                    <motion.div
                        layout
                        initial={{ opacity: 0, y: -10, scale: 0.96 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -8, scale: 0.97 }}
                        transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                        className="pointer-events-auto flex items-center gap-0.5 rounded-full border border-white/10
                            bg-black/60 backdrop-blur-2xl px-1.5 py-1 max-w-[92vw]
                            shadow-[0_10px_40px_rgba(0,0,0,0.55),inset_0_1px_0_rgba(255,255,255,0.05)]"
                    >
                        <div className="pl-1.5 pr-1 text-amber-300/60" title={active ? 'Timers' : 'Assistant stopped'}>
                            {active ? <TimerIcon size={13} /> : <WifiOff size={12} className="text-white/25" />}
                        </div>

                        <div className="flex items-center gap-0.5 max-w-[62vw] overflow-x-auto scrollbar-hide">
                            <AnimatePresence initial={false} mode="popLayout">
                                {timers.map((timer) => (
                                    <TimerChip key={timer.id} timer={timer} now={now} onCancel={cancelTimer} />
                                ))}
                            </AnimatePresence>
                        </div>

                        {hasTimers && <div className="mx-1 h-4 w-px bg-white/10" />}

                        <motion.button
                            whileHover={{ rotate: 90 }}
                            whileTap={{ scale: 0.9 }}
                            onClick={() => setComposerOpen((open) => !open)}
                            title="New timer"
                            className={`p-1.5 rounded-full transition-colors
                                ${composerOpen
                                    ? 'text-black bg-amber-300 shadow-[0_0_16px_rgba(245,158,11,0.35)]'
                                    : 'text-amber-300/70 hover:text-amber-200 hover:bg-amber-500/10'}`}
                        >
                            <Plus size={13} />
                        </motion.button>
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Tiny, always-there launcher when nothing is running */}
            {!hasTimers && !composerOpen && (
                <motion.button
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    onClick={() => setComposerOpen(true)}
                    title="New timer"
                    className="pointer-events-auto flex items-center gap-1.5 rounded-full border border-white/[0.06]
                        bg-black/25 backdrop-blur-md px-2 py-0.5 text-[9px] tracking-widest uppercase text-white/20
                        hover:text-amber-300/80 hover:border-amber-400/20 hover:bg-black/45 transition-all duration-300"
                >
                    <TimerIcon size={9} />
                    timer
                </motion.button>
            )}

            <AnimatePresence initial={false}>
                {composerOpen && (
                    <motion.div
                        ref={composerRef}
                        initial={{ opacity: 0, y: -8, scale: 0.97 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -6, scale: 0.98 }}
                        transition={{ type: 'spring', stiffness: 440, damping: 32 }}
                        className="pointer-events-auto w-[340px] rounded-2xl border border-white/10 bg-black/70
                            backdrop-blur-2xl p-3 shadow-[0_18px_50px_rgba(0,0,0,0.6)]"
                    >
                        <div className="flex flex-wrap gap-1.5">
                            {PRESETS.map((preset) => (
                                <motion.button
                                    key={preset.label}
                                    whileHover={{ y: -1 }}
                                    whileTap={{ scale: 0.94 }}
                                    onClick={() => createTimer(preset.seconds)}
                                    className="px-2.5 py-1 rounded-lg text-[10px] font-mono text-amber-200/80
                                        border border-amber-500/20 bg-amber-500/[0.06]
                                        hover:bg-amber-500/15 hover:border-amber-400/40 transition-colors"
                                >
                                    {preset.label}
                                </motion.button>
                            ))}
                        </div>

                        <div className="mt-2.5 flex items-center gap-2">
                            <input
                                value={label}
                                onChange={(e) => setLabel(e.target.value)}
                                onKeyDown={onKeyDown}
                                placeholder="What's it for?"
                                className="flex-1 min-w-0 bg-white/[0.04] border border-white/10 rounded-lg px-2.5 py-1.5
                                    text-xs text-white/90 placeholder-white/25 outline-none
                                    focus:border-amber-400/40 focus:bg-white/[0.06] transition-colors"
                            />
                            <div className="flex items-center gap-1 shrink-0">
                                <input
                                    value={minutes}
                                    onChange={(e) => setMinutes(e.target.value.replace(/\D/g, '').slice(0, 3))}
                                    onKeyDown={onKeyDown}
                                    placeholder="00"
                                    inputMode="numeric"
                                    className="w-9 bg-white/[0.04] border border-white/10 rounded-lg px-1.5 py-1.5 text-center
                                        font-mono text-xs text-white/90 placeholder-white/25 outline-none focus:border-amber-400/40"
                                />
                                <span className="text-white/25 text-xs">:</span>
                                <input
                                    value={seconds}
                                    onChange={(e) => setSeconds(e.target.value.replace(/\D/g, '').slice(0, 2))}
                                    onKeyDown={onKeyDown}
                                    placeholder="00"
                                    inputMode="numeric"
                                    className="w-9 bg-white/[0.04] border border-white/10 rounded-lg px-1.5 py-1.5 text-center
                                        font-mono text-xs text-white/90 placeholder-white/25 outline-none focus:border-amber-400/40"
                                />
                            </div>
                        </div>

                        <div className="mt-2.5 flex items-center gap-2">
                            <motion.button
                                whileHover={{ scale: 1.01 }}
                                whileTap={{ scale: 0.97 }}
                                onClick={() => createTimer()}
                                disabled={totalSeconds <= 0}
                                className={`flex-1 flex items-center justify-center gap-2 py-1.5 rounded-lg text-[10px] font-bold tracking-wider
                                    border transition-all duration-200
                                    ${totalSeconds > 0
                                        ? 'text-black bg-gradient-to-r from-amber-300 to-orange-400 border-amber-200/40 shadow-[0_0_18px_rgba(245,158,11,0.25)]'
                                        : 'text-white/25 bg-white/[0.03] border-white/10 cursor-not-allowed'}`}
                            >
                                <Play size={11} fill="currentColor" />
                                START
                            </motion.button>
                            {pulse && (
                                <motion.span
                                    initial={{ opacity: 0, scale: 0.6 }}
                                    animate={{ opacity: 1, scale: 1 }}
                                    className="text-emerald-400"
                                >
                                    <Check size={15} />
                                </motion.span>
                            )}
                        </div>

                        <p className="mt-1.5 text-[9px] text-white/25 text-center">
                            Timers keep running if you close this panel.
                        </p>
                    </motion.div>
                )}
            </AnimatePresence>

            <AnimatePresence>
                {finished.length > 0 && (
                    <motion.div
                        key={finished[0].at}
                        initial={{ opacity: 0, y: -6, scale: 0.96 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -4, scale: 0.97 }}
                        transition={{ type: 'spring', stiffness: 420, damping: 30 }}
                        className="pointer-events-auto flex items-center gap-2 rounded-full border border-amber-400/40
                            bg-gradient-to-r from-amber-500/25 to-red-500/15 backdrop-blur-2xl
                            px-3 py-1.5 shadow-[0_10px_30px_rgba(0,0,0,0.45)]"
                    >
                        <motion.span
                            animate={{ rotate: [0, -14, 14, -8, 8, 0] }}
                            transition={{ duration: 0.7 }}
                            className="text-amber-300"
                        >
                            <Bell size={13} />
                        </motion.span>
                        <span className="text-[10px] uppercase tracking-widest text-amber-300/70">
                            {finished[0].reminder ? 'Reminder' : 'Timer'}
                        </span>
                        <span className="max-w-[150px] truncate text-xs text-white/90">{finished[0].label}</span>
                    </motion.div>
                )}
            </AnimatePresence>

            <AnimatePresence>
                {error && (
                    <motion.div
                        initial={{ opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -4 }}
                        className="pointer-events-auto rounded-full border border-red-500/30 bg-red-500/15
                            backdrop-blur-md px-3 py-1 text-[10px] text-red-200"
                    >
                        {error}
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
};

export default TimerHUD;
