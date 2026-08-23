import React, { useState } from 'react';
import { Mic, MicOff, Settings, Power, Video, VideoOff, Hand, Plus } from 'lucide-react';

// Core, always-present system controls. Plugin launcher buttons are appended
// dynamically below based on `toolbarPlugins` - nothing plugin-specific is
// hardcoded here anymore.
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

    // List of { id, label, icon } for the plugins currently pinned to the
    // toolbar (see pluginRegistry.PLUGIN_META + the picker in SettingsWindow).
    toolbarPlugins = [],
    allPlugins = [],
    toolbarPluginIds = [],
    setToolbarPluginIds,
    openPluginIds = [],
    // (id) => void - toggles that plugin's window open/closed.
    onTogglePlugin,

    activeDragElement,
    position,
    onMouseDown
}) => {
    const [showPluginPicker, setShowPluginPicker] = useState(false);
    return (
        <div
            id="tools"
            onMouseDown={onMouseDown}
            className={`absolute px-6 py-3 transition-all duration-200 
                        backdrop-blur-xl bg-black/40 border border-white/10 shadow-2xl rounded-2xl`}
            style={{
                left: position.x,
                top: position.y,
                transform: 'translate(-50%, -50%) rotate(90deg)',
                pointerEvents: 'auto'
            }}
        >
            <div className="absolute inset-0 bg-[url('https://grainy-gradients.vercel.app/noise.svg')] opacity-5 pointer-events-none mix-blend-overlay rounded-full"></div>

            <div className="flex justify-center gap-6 relative z-10">
                {/* Power Button */}
                <button
                    onClick={onTogglePower}
                    className={`p-3 rounded-full border-2 transition-all duration-300 ${isConnected
                        ? 'border-green-500 bg-green-500/10 text-green-500 hover:bg-green-500/20 shadow-[0_0_15px_rgba(34,197,94,0.3)]'
                        : 'border-gray-600 bg-gray-600/10 text-gray-500 hover:bg-gray-600/20'
                        } `}
                    style={{ transform: 'rotate(-90deg)' }}
                >
                    <Power size={24} />
                </button>

                {/* Mute Button */}
                <button
                    onClick={onToggleMute}
                    disabled={!isConnected}
                    className={`p-3 rounded-full border-2 transition-all duration-300 ${!isConnected
                        ? 'border-gray-800 text-gray-800 cursor-not-allowed'
                        : isMuted
                            ? 'border-red-500 bg-red-500/10 text-red-500 hover:bg-red-500/20 shadow-[0_0_15px_rgba(239,68,68,0.3)]'
                            : 'border-cyan-500 bg-cyan-500/10 text-cyan-500 hover:bg-cyan-500/20 shadow-[0_0_15px_rgba(6,182,212,0.3)]'
                        } `}
                    style={{ transform: 'rotate(-90deg)' }}
                >
                    {isMuted ? <MicOff size={24} /> : <Mic size={24} />}
                </button>

                {/* Video Button */}
                <button
                    onClick={onToggleVideo}
                    className={`p-3 rounded-full border-2 transition-all duration-300 ${isVideoOn
                        ? 'border-purple-500 bg-purple-500/10 text-purple-500 hover:bg-purple-500/20 shadow-[0_0_15px_rgba(168,85,247,0.3)]'
                        : 'border-cyan-900 text-cyan-700 hover:border-cyan-500 hover:text-cyan-500'
                        } `}
                    style={{ transform: 'rotate(-90deg)' }}
                >
                    {isVideoOn ? <Video size={24} /> : <VideoOff size={24} />}
                </button>

                {/* Settings Button */}
                <button
                    onClick={onToggleSettings}
                    className={`p-3 rounded-full border-2 transition-all ${showSettings ? 'border-cyan-400 text-cyan-400 bg-cyan-900/20' : 'border-cyan-900 text-cyan-700 hover:border-cyan-500 hover:text-cyan-500'
                        } `}
                    style={{ transform: 'rotate(-90deg)' }}
                >
                    <Settings size={24} />
                </button>

                {/* Hand Tracking Toggle */}
                <button
                    onClick={onToggleHand}
                    className={`p-3 rounded-full border-2 transition-all duration-300 ${isHandTrackingEnabled
                        ? 'border-orange-500 bg-orange-500/10 text-orange-500 hover:bg-orange-500/20 shadow-[0_0_15px_rgba(249,115,22,0.3)]'
                        : 'border-cyan-900 text-cyan-700 hover:border-cyan-500 hover:text-cyan-500'
                        } `}
                    style={{ transform: 'rotate(-90deg)' }}
                >
                    <Hand size={24} />
                </button>

                {/* Plugin launcher buttons - fully data-driven. Each plugin
                    supplies its own icon/label via `pluginMeta` on the
                    component (see pluginRegistry.jsx); this list is just
                    whichever ones the user pinned via SettingsWindow's picker. */}
                {toolbarPlugins.map(({ id, label, icon: Icon }) => {
                    if (!Icon) return null;
                    const isOpen = openPluginIds.includes(id);
                    return (
                        <button
                            key={id}
                            onClick={() => onTogglePlugin && onTogglePlugin(id)}
                            title={label}
                            className={`p-3 rounded-full border-2 transition-all duration-300 ${isOpen
                                ? 'border-cyan-400 bg-cyan-400/10 text-cyan-400 hover:bg-cyan-400/20 shadow-[0_0_15px_rgba(34,211,238,0.3)]'
                                : 'border-cyan-900 text-cyan-700 hover:border-cyan-500 hover:text-cyan-500'
                                } `}
                            style={{ transform: 'rotate(-90deg)' }}
                        >
                            <Icon size={24} />
                        </button>
                    );
                })}
                <div className="relative" style={{ transform: 'rotate(-90deg)' }}>
                    <button
                        onClick={() => setShowPluginPicker(v => !v)}
                        title="Manage toolbar shortcuts"
                        className={`p-3 rounded-full border-2 transition-all duration-300 ${showPluginPicker
                            ? 'border-cyan-400 bg-cyan-400/10 text-cyan-400 hover:bg-cyan-400/20 shadow-[0_0_15px_rgba(34,211,238,0.3)]'
                            : 'border-cyan-900 text-cyan-700 hover:border-cyan-500 hover:text-cyan-500'
                            } `}
                    >
                        <Plus size={24} />
                    </button>

                    {showPluginPicker && (
                        <div className="absolute left-full top-1/2 -translate-y-1/2 ml-3 w-52 max-h-64 overflow-y-auto backdrop-blur-xl bg-black/80 border border-cyan-900/50 rounded-xl shadow-2xl p-2 z-50">
                            <div className="text-[10px] text-cyan-400 uppercase tracking-wider px-1 pb-2 opacity-80">
                                Toolbar Shortcuts
                            </div>
                            {allPlugins.length === 0 && (
                                <p className="text-[10px] text-gray-500 italic px-1">No plugins available.</p>
                            )}
                            {allPlugins.map(({ id, label }) => {
                                const isPinned = toolbarPluginIds.includes(id);
                                return (
                                    <label
                                        key={id}
                                        className="flex items-center justify-between text-xs text-red-100/80 px-2 py-1.5 rounded hover:bg-white/5 cursor-pointer"
                                    >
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
                                            className="accent-cyan-500"
                                        />
                                    </label>
                                );
                            })}
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};

export default ToolsModule;
