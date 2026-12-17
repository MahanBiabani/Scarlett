import React, { useEffect, useRef, useState } from 'react';
import { Globe, X, Check, Ban } from 'lucide-react';

/**
 * BrowserWindow — Live view of the Scarlett Web Agent.
 *
 * data shape (from App.jsx activeWindows['browser']):
 *   {
 *     image: string | null,   // base64 PNG screenshot
 *     logs:  string[],        // rolling log lines (last 50)
 *     hitl:  boolean,         // true when agent needs human confirmation
 *   }
 *
 * Socket events emitted by this component:
 *   prompt_web_agent  { prompt }   — send a manual command to the agent
 *   plugin_action     { plugin: 'web', action: 'approve_web_action', payload: {} }
 *   plugin_action     { plugin: 'web', action: 'cancel_web_action',  payload: {} }
 */
const BrowserWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const [input, setInput] = useState('');
    const logsEndRef = useRef(null);

    const imageSrc = data.image;
    const logs     = data.logs  || [];
    const needsHitl = data.hitl === true;

    // Auto-scroll logs
    useEffect(() => {
        logsEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, [logs]);

    // Manual prompt from the input bar
    const handleSend = () => {
        if (!input.trim() || !socket) return;
        socket.emit('prompt_web_agent', { prompt: input });
        setInput('');
    };

    // HITL helpers — route through the generic plugin_action event so
    // server.py's handle_plugin_action dispatcher finds approve/cancel_web_action.
    const handleApprove = () => {
        socket?.emit('plugin_action', {
            plugin:  'web',
            action:  'approve_web_action',
            payload: {},
        });
    };

    const handleCancel = () => {
        socket?.emit('plugin_action', {
            plugin:  'web',
            action:  'cancel_web_action',
            payload: {},
        });
    };

    return (
        <div
            id="browser"
            className={`absolute flex flex-col transition-all duration-200 
                backdrop-blur-xl bg-black/40 border border-white/10 shadow-2xl overflow-hidden rounded-lg
                ${activeDragElement === 'browser' ? 'ring-2 ring-green-500 bg-green-500/10' : ''}
            `}
            style={{
                left:      position?.x || window.innerWidth  / 2,
                top:       position?.y || window.innerHeight / 2,
                transform: 'translate(-50%, -50%)',
                width:     550,
                height:    needsHitl ? 420 : 380,   // extra height when HITL bar visible
                pointerEvents: 'auto',
                zIndex,
            }}
        >
            {/* ── Header / drag handle ─────────────────────────────────── */}
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown?.(e, 'browser')}
                className="h-8 bg-[#222] border-b border-gray-700 flex items-center justify-between px-2 shrink-0 cursor-grab active:cursor-grabbing"
            >
                <div className="flex items-center gap-2 text-gray-300 text-xs font-mono">
                    <Globe size={14} className="text-red-500" />
                    <span>WEB_AGENT_VIEW</span>
                    {needsHitl && (
                        <span className="ml-2 text-yellow-400 animate-pulse">⚠ AWAITING CONFIRMATION</span>
                    )}
                </div>
                <button
                    onClick={onClose}
                    className="hover:bg-red-500/20 text-gray-400 hover:text-red-400 p-1 rounded transition-colors"
                >
                    <X size={14} />
                </button>
            </div>

            {/* ── Browser screenshot ───────────────────────────────────── */}
            <div className="flex-1 relative bg-black flex items-center justify-center overflow-hidden">
                {imageSrc ? (
                    <img
                        src={`data:image/jpeg;base64,${imageSrc}`}
                        alt="Browser View"
                        className="max-w-full max-h-full object-contain"
                    />
                ) : (
                    <div className="flex flex-col items-center gap-2">
                        <div className="text-gray-600 text-xs font-mono animate-pulse">
                            Waiting for browser stream...
                        </div>
                    </div>
                )}
            </div>

            {/* ── HITL confirmation bar (shown only when agent is paused) ─ */}
            {needsHitl && (
                <div className="h-10 bg-yellow-900/30 border-t border-yellow-500/40 flex items-center justify-between px-3 gap-2 shrink-0">
                    <span className="text-yellow-300 text-xs font-mono truncate flex-1">
                        Agent waiting for your approval...
                    </span>
                    <button
                        onClick={handleApprove}
                        className="flex items-center gap-1 px-2 py-1 bg-green-700/60 hover:bg-green-600/80 text-green-200 text-xs font-mono rounded transition-colors"
                    >
                        <Check size={12} /> Approve
                    </button>
                    <button
                        onClick={handleCancel}
                        className="flex items-center gap-1 px-2 py-1 bg-red-700/60 hover:bg-red-600/80 text-red-200 text-xs font-mono rounded transition-colors"
                    >
                        <Ban size={12} /> Cancel
                    </button>
                </div>
            )}

            {/* ── Manual input bar ─────────────────────────────────────── */}
            <div className="h-10 bg-[#161616] border-t border-gray-800 flex items-center px-2 gap-2 shrink-0">
                <span className="text-red-500 font-mono text-xs">{'>'}</span>
                <input
                    type="text"
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                    placeholder="Enter command for Web Agent..."
                    className="flex-1 bg-transparent border-none outline-none text-gray-300 text-xs font-mono placeholder-gray-600"
                />
            </div>

            {/* ── Log panel ────────────────────────────────────────────── */}
            <div className="h-24 bg-black/90 backdrop-blur border-t border-gray-800 p-2 font-mono text-[10px] overflow-y-auto text-green-500/80 shrink-0">
                {logs.map((log, i) => (
                    <div key={i} className="mb-1 border-l-2 border-red-900 pl-1 break-words">
                        <span className="opacity-50 mr-2">
                            [{new Date().toLocaleTimeString().split(' ')[0]}]
                        </span>
                        {log}
                    </div>
                ))}
                <div ref={logsEndRef} />
            </div>
        </div>
    );
};

BrowserWindow.pluginMeta = {
    label: "Web Agent",
    icon: Globe,
};

export default BrowserWindow;