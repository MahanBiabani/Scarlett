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
    const tone = urgent ? ' is-urgent' : warning ? ' is-warning' : '';

    return (
        <motion.div
            layout
            initial={{ opacity: 0, width: 0, scale: 0.9 }}
            animate={{ opacity: 1, width: 'auto', scale: 1 }}
            exit={{ opacity: 0, width: 0, scale: 0.9 }}
            transition={{ type: 'spring', stiffness: 420, damping: 34 }}
            className={`timer-chip${tone}`}
        >
            <div className="timer-chip-body">
                <div className="timer-chip-row">
                    <span className="timer-chip-label">{timer.label}</span>
                    <span className="timer-chip-time">{formatClock(remaining)}</span>
                </div>
                <div className="timer-bar">
                    <div className="timer-bar-fill" style={{ width: `${(1 - progress) * 100}%` }} />
                </div>
            </div>

            <button
                onClick={() => onCancel(timer.id)}
                title="Cancel timer"
                aria-label={`Cancel ${timer.label}`}
                className="timer-chip-cancel"
            >
                <X size={12} />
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
        <div ref={containerRef} className="timer-hud">
            <AnimatePresence initial={false}>
                {(hasTimers || composerOpen) && (
                    <motion.div
                        layout
                        initial={{ opacity: 0, y: -10, scale: 0.96 }}
                        animate={{ opacity: 1, y: 0, scale: 1 }}
                        exit={{ opacity: 0, y: -8, scale: 0.97 }}
                        transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                        className="timer-pill"
                    >
                        <div className="timer-pill-icon" title={active ? 'Timers' : 'Assistant stopped'}>
                            {active ? <TimerIcon size={14} /> : <WifiOff size={13} />}
                        </div>

                        <div className="timer-chips">
                            <AnimatePresence initial={false} mode="popLayout">
                                {timers.map((timer) => (
                                    <TimerChip key={timer.id} timer={timer} now={now} onCancel={cancelTimer} />
                                ))}
                            </AnimatePresence>
                        </div>

                        {hasTimers && <div className="timer-divider" />}

                        <button
                            onClick={() => setComposerOpen((open) => !open)}
                            title="New timer"
                            aria-label="New timer"
                            aria-expanded={composerOpen}
                            className={`timer-add${composerOpen ? ' is-open' : ''}`}
                        >
                            <Plus size={14} />
                        </button>
                    </motion.div>
                )}
            </AnimatePresence>

            {!hasTimers && !composerOpen && (
                <motion.button
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    onClick={() => setComposerOpen(true)}
                    title="New timer"
                    className="timer-launch"
                >
                    <TimerIcon size={12} />
                    Timer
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
                        className="timer-composer"
                    >
                        <div className="timer-presets">
                            {PRESETS.map((preset) => (
                                <button
                                    key={preset.label}
                                    onClick={() => createTimer(preset.seconds)}
                                    className="chip"
                                >
                                    {preset.label}
                                </button>
                            ))}
                        </div>

                        <div className="timer-fields">
                            <input
                                value={label}
                                onChange={(e) => setLabel(e.target.value)}
                                onKeyDown={onKeyDown}
                                placeholder="What is it for?"
                                dir="auto"
                                aria-label="Timer label"
                                className="field timer-label-input"
                            />
                            <div className="timer-time-inputs">
                                <input
                                    value={minutes}
                                    onChange={(e) => setMinutes(e.target.value.replace(/\D/g, '').slice(0, 3))}
                                    onKeyDown={onKeyDown}
                                    placeholder="00"
                                    inputMode="numeric"
                                    aria-label="Minutes"
                                    className="field timer-time-input"
                                />
                                <span>:</span>
                                <input
                                    value={seconds}
                                    onChange={(e) => setSeconds(e.target.value.replace(/\D/g, '').slice(0, 2))}
                                    onKeyDown={onKeyDown}
                                    placeholder="00"
                                    inputMode="numeric"
                                    aria-label="Seconds"
                                    className="field timer-time-input"
                                />
                            </div>
                        </div>

                        <div className="timer-actions">
                            <button
                                onClick={() => createTimer()}
                                disabled={totalSeconds <= 0}
                                className="btn btn-primary timer-start"
                            >
                                <Play size={12} fill="currentColor" />
                                Start
                            </button>
                            {pulse && (
                                <motion.span
                                    initial={{ opacity: 0, scale: 0.6 }}
                                    animate={{ opacity: 1, scale: 1 }}
                                    className="timer-ok"
                                >
                                    <Check size={16} />
                                </motion.span>
                            )}
                        </div>

                        <p className="timer-hint">Timers keep running if you close this panel.</p>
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
                        className="toast"
                    >
                        <motion.span
                            animate={{ rotate: [0, -14, 14, -8, 8, 0] }}
                            transition={{ duration: 0.7 }}
                            className="toast-icon"
                        >
                            <Bell size={14} />
                        </motion.span>
                        <span className="toast-kind">{finished[0].reminder ? 'Reminder' : 'Timer done'}</span>
                        <span className="toast-text" dir="auto">{finished[0].label}</span>
                    </motion.div>
                )}
            </AnimatePresence>

            <AnimatePresence>
                {error && (
                    <motion.div
                        initial={{ opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -4 }}
                        className="toast toast-error"
                    >
                        {error}
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
};

export default TimerHUD;
