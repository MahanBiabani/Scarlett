import React, { useState, useEffect } from 'react';
import { X, ExternalLink } from 'lucide-react';
import { PLUGIN_META } from '../pluginRegistry';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';

const Switch = ({ checked, onChange, label }) => (
    <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        onClick={onChange}
        className="switch"
    >
        <span />
    </button>
);

const SettingsWindow = ({
    socket,
    micDevices,
    speakerDevices,
    webcamDevices,
    selectedMicId,
    setSelectedMicId,
    selectedSpeakerId,
    setSelectedSpeakerId,
    selectedWebcamId,
    setSelectedWebcamId,
    cursorSensitivity,
    setCursorSensitivity,
    isCameraFlipped,
    setIsCameraFlipped,
    handleFileUpload,
    toolbarPluginIds = [],
    setToolbarPluginIds,
    onClose
}) => {
    const [permissions, setPermissions] = useState({});
    const [faceAuthEnabled, setFaceAuthEnabled] = useState(false);
    const [tools, setTools] = useState([]);

    useEffect(() => {
        fetch(`${BACKEND_URL}/api/tools/list`)
            .then(res => res.json())
            .then(setTools)
            .catch(err => console.error('Failed to load tools list:', err));
    }, []);

    const toggleToolbarPlugin = (id) => {
        if (!setToolbarPluginIds) return;
        const isSelected = toolbarPluginIds.includes(id);
        if (isSelected) {
            setToolbarPluginIds(toolbarPluginIds.filter(p => p !== id));
        } else {
            setToolbarPluginIds([...toolbarPluginIds, id]);
        }
    };

    useEffect(() => {
        socket.emit('get_settings');

        const handleSettings = (settings) => {
            console.log("Received settings:", settings);
            if (settings) {
                if (settings.tool_permissions) setPermissions(settings.tool_permissions);
                if (typeof settings.face_auth_enabled !== 'undefined') {
                    setFaceAuthEnabled(settings.face_auth_enabled);
                    localStorage.setItem('face_auth_enabled', settings.face_auth_enabled);
                }
            }
        };

        socket.on('settings', handleSettings);

        return () => {
            socket.off('settings', handleSettings);
        };
    }, [socket]);

    const togglePermission = (toolId) => {
        const currentVal = permissions[toolId] !== false;
        const nextVal = !currentVal;
        socket.emit('update_settings', { tool_permissions: { [toolId]: nextVal } });
    };

    const toggleFaceAuth = () => {
        const newVal = !faceAuthEnabled;
        setFaceAuthEnabled(newVal);
        localStorage.setItem('face_auth_enabled', newVal);
        socket.emit('update_settings', { face_auth_enabled: newVal });
    };

    const toggleCameraFlip = () => {
        const newVal = !isCameraFlipped;
        setIsCameraFlipped(newVal);
        socket.emit('update_settings', { camera_flipped: newVal });
    };

    const openFullSettings = () => {
        const { shell } = window.require('electron');
        shell.openExternal(`${BACKEND_URL}/full-settings`);
    };

    return (
        <aside className="drawer" aria-label="Settings">
            <header className="drawer-head">
                <h2 className="drawer-title">Settings</h2>
                <button onClick={onClose} className="icon-btn" aria-label="Close settings">
                    <X size={16} />
                </button>
            </header>

            <div className="drawer-body">
                <section className="set-section">
                    <h3 className="set-heading">Security</h3>
                    <div className="set-row">
                        <span>Face authentication</span>
                        <Switch checked={faceAuthEnabled} onChange={toggleFaceAuth} label="Face authentication" />
                    </div>
                </section>

                <section className="set-section">
                    <h3 className="set-heading">Devices</h3>
                    <label className="set-field">
                        <span className="set-label">Microphone</span>
                        <select
                            value={selectedMicId}
                            onChange={(e) => setSelectedMicId(e.target.value)}
                            className="select"
                        >
                            {micDevices.map((device, i) => (
                                <option key={device.deviceId} value={device.deviceId}>
                                    {device.label || `Microphone ${i + 1}`}
                                </option>
                            ))}
                        </select>
                    </label>

                    <label className="set-field">
                        <span className="set-label">Speaker</span>
                        <select
                            value={selectedSpeakerId}
                            onChange={(e) => setSelectedSpeakerId(e.target.value)}
                            className="select"
                        >
                            {speakerDevices.map((device, i) => (
                                <option key={device.deviceId} value={device.deviceId}>
                                    {device.label || `Speaker ${i + 1}`}
                                </option>
                            ))}
                        </select>
                    </label>

                    <label className="set-field">
                        <span className="set-label">Webcam</span>
                        <select
                            value={selectedWebcamId}
                            onChange={(e) => setSelectedWebcamId(e.target.value)}
                            className="select"
                        >
                            {webcamDevices.map((device, i) => (
                                <option key={device.deviceId} value={device.deviceId}>
                                    {device.label || `Camera ${i + 1}`}
                                </option>
                            ))}
                        </select>
                    </label>
                </section>

                <section className="set-section">
                    <h3 className="set-heading">Gestures</h3>
                    <label className="set-field">
                        <span className="set-label set-label-split">
                            <span>Cursor sensitivity</span>
                            <span className="set-value">{cursorSensitivity}x</span>
                        </span>
                        <input
                            type="range"
                            min="1.0"
                            max="5.0"
                            step="0.1"
                            value={cursorSensitivity}
                            onChange={(e) => setCursorSensitivity(parseFloat(e.target.value))}
                            className="range"
                        />
                    </label>
                    <div className="set-row">
                        <span>Mirror the camera</span>
                        <Switch checked={isCameraFlipped} onChange={toggleCameraFlip} label="Mirror the camera" />
                    </div>
                </section>

                <section className="set-section">
                    <h3 className="set-heading">
                        Tool permissions <span className="set-count">{tools.length}</span>
                    </h3>
                    <div className="perm-list">
                        {tools.length === 0 && (
                            <p className="set-note">Loading tools…</p>
                        )}
                        {tools.map((tool) => {
                            const enabled = permissions[tool.name] !== false;
                            const label = tool.name
                                .split('_')
                                .map(w => w.charAt(0).toUpperCase() + w.slice(1))
                                .join(' ');
                            return (
                                <div key={tool.name} title={tool.description} className="set-row perm-row">
                                    <span className="perm-name">{label}</span>
                                    <Switch checked={enabled} onChange={() => togglePermission(tool.name)} label={label} />
                                </div>
                            );
                        })}
                    </div>
                </section>

                <section className="set-section">
                    <h3 className="set-heading">Memory</h3>
                    <label className="set-field">
                        <span className="set-label">Add a .txt file as context for the chat</span>
                        <input
                            type="file"
                            accept=".txt"
                            onChange={handleFileUpload}
                            className="file"
                        />
                    </label>
                </section>
            </div>

            <footer className="drawer-foot">
                <button onClick={openFullSettings} className="btn btn-block">
                    <ExternalLink size={14} />
                    Open full settings in browser
                </button>
            </footer>
        </aside>
    );
};

export default SettingsWindow;
