import React, { useState } from 'react';
import { Mic, MicOff, Settings, Power, Video, VideoOff, Hand, Plus } from 'lucide-react';

const ToolsModule = ({
    isConnected,
    isMuted,
    isVideoOn,
    isHandTrackingEnabled,
    showSettings,
    onTogglePower,
    onToggleMute,
    onToggleVideo,
    onToggleSettings,
    onToggleHand,
    toolbarPlugins = [],
    allPlugins = [],
    toolbarPluginIds = [],
    setToolbarPluginIds,
    openPluginIds = [],
    onTogglePlugin
}) => {
    const [showPluginPicker, setShowPluginPicker] = useState(false);

    return (
        <nav id="tools" className="rail" aria-label="Controls">
            <button
                onClick={onTogglePower}
                aria-pressed={isConnected}
                title={isConnected ? 'Turn Scarlett off' : 'Turn Scarlett on'}
                className="rail-btn rail-power"
            >
                <Power size={20} />
            </button>

            <button
                onClick={onToggleMute}
                disabled={!isConnected}
                aria-pressed={isConnected && !isMuted}
                title={isMuted ? 'Unmute microphone' : 'Mute microphone'}
                className={`rail-btn${isConnected && isMuted ? ' rail-alert' : ''}`}
            >
                {isMuted ? <MicOff size={20} /> : <Mic size={20} />}
            </button>

            <button
                onClick={onToggleVideo}
                aria-pressed={isVideoOn}
                title={isVideoOn ? 'Turn camera off' : 'Turn camera on'}
                className="rail-btn"
            >
                {isVideoOn ? <Video size={20} /> : <VideoOff size={20} />}
            </button>

            <button
                onClick={onToggleHand}
                aria-pressed={isHandTrackingEnabled}
                title="Hand tracking"
                className="rail-btn"
            >
                <Hand size={20} />
            </button>

            {toolbarPlugins.length > 0 && <div className="rail-sep" />}

            {toolbarPlugins.map(({ id, label, icon: Icon }) => {
                if (!Icon) return null;
                const isOpen = openPluginIds.includes(id);
                return (
                    <button
                        key={id}
                        onClick={() => onTogglePlugin && onTogglePlugin(id)}
                        aria-pressed={isOpen}
                        title={label}
                        className="rail-btn"
                    >
                        <Icon size={20} />
                    </button>
                );
            })}

            <div className="rail-spacer" />

            <div className="rail-slot">
                <button
                    onClick={() => setShowPluginPicker(v => !v)}
                    aria-expanded={showPluginPicker}
                    title="Choose which tools appear here"
                    className="rail-btn"
                >
                    <Plus size={20} />
                </button>

                {showPluginPicker && (
                    <div className="picker">
                        <p className="picker-title">Tools in this sidebar</p>
                        {allPlugins.length === 0 && (
                            <p className="picker-empty">No plugins installed.</p>
                        )}
                        {allPlugins.map(({ id, label }) => {
                            const isPinned = toolbarPluginIds.includes(id);
                            return (
                                <label key={id} className="picker-row">
                                    <span>{label}</span>
                                    <input
                                        type="checkbox"
                                        checked={isPinned}
                                        onChange={() => {
                                            if (!setToolbarPluginIds) return;
                                            setToolbarPluginIds(
                                                isPinned
                                                    ? toolbarPluginIds.filter(p => p !== id)
                                                    : [...toolbarPluginIds, id]
                                            );
                                        }}
                                    />
                                </label>
                            );
                        })}
                    </div>
                )}
            </div>

            <button
                onClick={onToggleSettings}
                aria-pressed={showSettings}
                title="Settings"
                className="rail-btn"
            >
                <Settings size={20} />
            </button>
        </nav>
    );
};

export default ToolsModule;
