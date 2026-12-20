import React, { useState, useEffect } from 'react';
import { X, RefreshCw, Power, Sun, Palette, Lightbulb } from 'lucide-react';

const KasaWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const devices = data.devices || [];

    const [isThinking, setIsThinking] = useState(false);
    const [loadingDevices, setLoadingDevices] = useState({});

    useEffect(() => {
        if (!socket) return;

        const onUpdate = (updateData) => {
            if (updateData && updateData.ip) {
                setLoadingDevices(prev => {
                    const next = { ...prev };
                    delete next[updateData.ip];
                    return next;
                });
            }
        };

        socket.on('kasa_update', onUpdate);
        return () => socket.off('kasa_update', onUpdate);
    }, [socket]);

    useEffect(() => {
        if (devices && devices.length > 0) {
            setIsThinking(false);
        }
    }, [devices]);

    const handleDiscover = () => {
        setIsThinking(true);
        socket.emit('discover_kasa');
        setTimeout(() => setIsThinking(false), 10000);
    };

    const handleToggle = (ip, currentState) => {
        setLoadingDevices(prev => ({ ...prev, [ip]: true }));
        socket.emit('control_kasa', {
            ip: ip,
            action: currentState ? 'off' : 'on'
        });
    };

    const handleBrightness = (ip, val) => {
        socket.emit('control_kasa', {
            ip: ip,
            action: 'brightness',
            value: parseInt(val)
        });
    };

    const handleColor = (ip, hue) => {
        socket.emit('control_kasa', {
            ip: ip,
            action: 'color',
            value: { h: parseInt(hue), s: 100, v: 100 }
        });
    };

    return (
        <div
            id="kasa"
            className={`win${activeDragElement === "kasa" ? " is-dragging" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: "translate(-50%, -50%)",
                width: 320,
                minHeight: 200,
                pointerEvents: 'auto',
                zIndex: zIndex
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'kasa')}
                className="win-head"
            >
                <span className="win-title">
                    <span className={`status-dot${devices.length > 0 ? ' is-on' : ''}`} />
                    Smart lights
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="win-body win-scroll">
                {devices.length === 0 && !isThinking && (
                    <div className="empty">
                        <p>No lights found. Make sure they are on the same network as this computer.</p>
                        <button onClick={handleDiscover} className="btn">
                            <RefreshCw size={14} /> Look for lights
                        </button>
                    </div>
                )}

                {isThinking && (
                    <div className="empty">
                        <div className="spinner" />
                        <p>Scanning the network…</p>
                    </div>
                )}

                {devices.map((dev) => (
                    <div key={dev.ip} className="device">
                        <div className="device-top">
                            <div className="device-id">
                                <span className="device-name">{dev.alias}</span>
                                <span className="device-meta">{dev.ip}</span>
                            </div>
                            <button
                                onClick={() => handleToggle(dev.ip, dev.is_on)}
                                disabled={loadingDevices[dev.ip]}
                                aria-pressed={!!dev.is_on}
                                aria-label={dev.is_on ? `Turn off ${dev.alias}` : `Turn on ${dev.alias}`}
                                className="device-toggle"
                            >
                                {loadingDevices[dev.ip] ? (
                                    <div className="spinner spinner-sm" />
                                ) : (
                                    <Power size={18} />
                                )}
                            </button>
                        </div>

                        {dev.has_brightness && dev.is_on && (
                            <div className="device-slider">
                                <Sun size={14} />
                                <input
                                    type="range"
                                    min="0"
                                    max="100"
                                    defaultValue={dev.brightness || 100}
                                    onChange={(e) => handleBrightness(dev.ip, e.target.value)}
                                    className="range"
                                    aria-label="Brightness"
                                />
                            </div>
                        )}

                        {dev.has_color && dev.is_on && (
                            <div className="device-slider">
                                <Palette size={14} />
                                <input
                                    type="range"
                                    min="0"
                                    max="360"
                                    defaultValue={(dev.hsv && dev.hsv.h) || 0}
                                    onChange={(e) => handleColor(dev.ip, e.target.value)}
                                    className="range range-hue"
                                    aria-label="Color"
                                    style={{
                                        background: 'linear-gradient(to right, red, yellow, lime, red, blue, magenta, red)'
                                    }}
                                />
                            </div>
                        )}
                    </div>
                ))}
            </div>

            {devices.length > 0 && (
                <div className="win-foot">
                    <button onClick={handleDiscover} className="icon-btn" title="Scan again" aria-label="Scan again">
                        <RefreshCw size={14} />
                    </button>
                </div>
            )}
        </div>
    );
};

KasaWindow.pluginMeta = {
    label: "Smart Lights",
    icon: Lightbulb,
};

export default KasaWindow;
