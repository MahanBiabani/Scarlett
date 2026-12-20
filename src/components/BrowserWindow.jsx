import React, { useEffect, useRef, useState } from 'react';
import { Globe, X, Check, Ban } from 'lucide-react';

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

    useEffect(() => {
        logsEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, [logs]);

    const handleSend = () => {
        if (!input.trim() || !socket) return;
        socket.emit('prompt_web_agent', { prompt: input });
        setInput('');
    };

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
            className={`win${activeDragElement === 'browser' ? ' is-dragging' : ''}`}
            style={{
                left:      position?.x || window.innerWidth  / 2,
                top:       position?.y || window.innerHeight / 2,
                transform: 'translate(-50%, -50%)',
                width:     550,
                height:    needsHitl ? 420 : 380,
                pointerEvents: 'auto',
                zIndex,
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown?.(e, 'browser')}
                className="win-head"
            >
                <span className="win-title">
                    <Globe size={14} />
                    Web agent
                    {needsHitl && (
                        <span className="tag tag-warn">Waiting for approval</span>
                    )}
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="web-view">
                {imageSrc ? (
                    <img
                        src={`data:image/jpeg;base64,${imageSrc}`}
                        alt="What the web agent sees"
                    />
                ) : (
                    <p className="web-wait">Waiting for the browser stream…</p>
                )}
            </div>

            {needsHitl && (
                <div className="web-approve">
                    <span>The agent needs your approval to continue.</span>
                    <button onClick={handleApprove} className="btn btn-sm btn-primary">
                        <Check size={12} /> Approve
                    </button>
                    <button onClick={handleCancel} className="btn btn-sm">
                        <Ban size={12} /> Cancel
                    </button>
                </div>
            )}

            <div className="web-input">
                <span>&gt;</span>
                <input
                    type="text"
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleSend()}
                    placeholder="Tell the web agent what to do"
                    dir="auto"
                    aria-label="Command for the web agent"
                />
            </div>

            <div className="web-logs">
                {logs.map((log, i) => (
                    <div key={i} className="web-log">
                        <span className="web-log-time">
                            {new Date().toLocaleTimeString().split(' ')[0]}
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
