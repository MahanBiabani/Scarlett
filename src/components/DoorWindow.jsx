import React, { useState, useEffect } from 'react';
import { X, RefreshCw, Sun, Palette, Lock, Unlock, DoorOpen } from 'lucide-react';

const DoorWindow = ({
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
            if (updateData && updateData.id) {
                setLoadingDevices(prev => {
                    const next = { ...prev };
                    delete next[updateData.id];
                    return next;
                });
            }
        };

        socket.on('door_update', onUpdate);
        return () => socket.off('door_update', onUpdate);
    }, [socket]);

    useEffect(() => {
        if (devices && devices.length > 0) {
            setIsThinking(false);
        }
    }, [devices]);

    const handleDiscover = () => {
        setIsThinking(true);
        socket.emit('discover_door');
        setTimeout(() => setIsThinking(false), 10000);
    };

    const handleToggle = (id, currentState) => {
        setLoadingDevices(prev => ({ ...prev, [id]: true }));
        socket.emit('control_door', {
            id: id,
            action: currentState ? 'off' : 'on'
        });
    };

    const handleBrightness = (id, val) => {
        socket.emit('control_door', {
            id: id,
            action: 'brightness',
            value: parseInt(val)
        });
    };

    const handleColor = (id, hue) => {
        socket.emit('control_door', {
            id: id,
            action: 'color',
            value: { h: parseInt(hue), s: 100, v: 100 }
        });
    };

    return (
        <div
            id="door"
            className={`win${activeDragElement === "door" ? " is-dragging" : ""}`}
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
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'door')}
                className="win-head"
            >
                <span className="win-title">
                    <span className={`status-dot${devices.length > 0 ? ' is-on' : ''}`} />
                    Doors
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="win-body win-scroll">
                {devices.length === 0 && !isThinking && (
                    <div className="empty">
                        <p>No doors found. Make sure they are on the same network as this computer.</p>
                        <button onClick={handleDiscover} className="btn">
                            <RefreshCw size={14} /> Look for doors
                        </button>
                    </div>
                )}

                {isThinking && (
                    <div className="empty">
                        <div className="spinner" />
                        <p>Looking for devices…</p>
                    </div>
                )}

                {devices.map((dev) => (
                    <div key={dev.id} className="device">
                        <div className="device-top">
                            <div className="device-id">
                                <span className="device-name">{dev.alias}</span>
                                <span className="device-meta">{dev.id}</span>
                            </div>
                            <button
                                onClick={() => handleToggle(dev.id, dev.is_on)}
                                disabled={loadingDevices[dev.id] || !dev.online}
                                aria-pressed={!!dev.is_on}
                                aria-label={dev.is_on ? `Close ${dev.alias}` : `Open ${dev.alias}`}
                                className="device-toggle"
                            >
                                {loadingDevices[dev.id] ? (
                                    <div className="spinner spinner-sm" />
                                ) : (
                                    dev.is_on ? <Unlock size={18} /> : <Lock size={18} />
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
                                    onChange={(e) => handleBrightness(dev.id, e.target.value)}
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
                                    onChange={(e) => handleColor(dev.id, e.target.value)}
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

DoorWindow.pluginMeta = {
    label: "Doors",
    icon: DoorOpen,
};

export default DoorWindow;
