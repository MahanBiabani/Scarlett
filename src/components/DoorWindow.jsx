import React, { useState, useEffect } from 'react';
import { X, RefreshCw, Lock, Unlock, DoorOpen } from 'lucide-react';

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
            if (updateData && updateData.ip) {
                setLoadingDevices(prev => {
                    const next = { ...prev };
                    delete next[updateData.ip];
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

    const handleToggleLock = (ip, isLocked) => {
        setLoadingDevices(prev => ({ ...prev, [ip]: true }));
        socket.emit('control_door', {
            ip: ip,
            action: isLocked ? 'unlock' : 'lock'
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
                width: 360,
                minHeight: 250,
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
                    Smart doors
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="win-body win-scroll">
                {devices.length === 0 && !isThinking && (
                    <div className="empty">
                        <p>No door locks found. Make sure they are on the same network as this computer.</p>
                        <button onClick={handleDiscover} className="btn">
                            <RefreshCw size={14} /> Look for doors
                        </button>
                    </div>
                )}

                {isThinking && (
                    <div className="empty">
                        <div className="spinner" />
                        <p>Scanning the network…</p>
                    </div>
                )}

                {devices.map((dev) => {
                    const isLocked = dev.is_locked ?? dev.is_on ?? false;
                    const isLoading = loadingDevices[dev.ip];

                    return (
                        <div key={dev.ip} className="device">
                            <div className="device-top">
                                <div className="device-id">
                                    <span className="device-name">{dev.alias}</span>
                                    <span className="device-meta">{dev.ip}</span>
                                    <span className={`device-state ${isLocked ? 'is-locked' : 'is-unlocked'}`}>
                                        {isLocked ? 'Locked' : 'Unlocked'}
                                    </span>
                                </div>
                                <button
                                    onClick={() => handleToggleLock(dev.ip, isLocked)}
                                    disabled={isLoading}
                                    title={isLocked ? 'Unlock door' : 'Lock door'}
                                    aria-label={isLocked ? `Unlock ${dev.alias}` : `Lock ${dev.alias}`}
                                    className={`device-toggle ${isLocked ? 'is-locked' : 'is-unlocked'}`}
                                >
                                    {isLoading ? (
                                        <div className="spinner spinner-sm" />
                                    ) : isLocked ? (
                                        <Lock size={18} />
                                    ) : (
                                        <Unlock size={18} />
                                    )}
                                </button>
                            </div>
                        </div>
                    );
                })}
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
    label: "Smart Door",
    icon: DoorOpen,
};

export default DoorWindow;
