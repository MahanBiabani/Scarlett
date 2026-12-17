import React, { useState, useEffect, useMemo } from "react";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { vscDarkPlus } from "react-syntax-highlighter/dist/esm/styles/prism";
import { Code2, X, Copy, Check, FileCode } from "lucide-react";

// Small color dot per language, purely cosmetic (mirrors VS Code's file-type colors)
const LANGUAGE_COLORS = {
    python: "#3572A5",
    javascript: "#f1c40f",
    typescript: "#3178c6",
    jsx: "#61dafb",
    tsx: "#61dafb",
    html: "#e34c26",
    css: "#563d7c",
    json: "#8bc34a",
    java: "#b07219",
    c: "#555555",
    cpp: "#f34b7d",
    csharp: "#178600",
    go: "#00ADD8",
    rust: "#dea584",
    php: "#777bb4",
    ruby: "#cc342d",
    sql: "#e38c00",
    bash: "#89e051",
    yaml: "#cb171e",
    markdown: "#ffffff",
    plaintext: "#9ca3af",
};

const languageColor = (lang) => LANGUAGE_COLORS[lang] || "#9ca3af";

const CodeViewerWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {},
}) => {
    const [state, setState] = useState({ title: "", note: "", files: [] });
    const [activeIndex, setActiveIndex] = useState(0);
    const [copied, setCopied] = useState(false);

    // Seed from whatever was passed in initially
    useEffect(() => {
        if (data && (data.files?.length || data.title || data.note)) {
            setState({ title: data.title || "", note: data.note || "", files: data.files || [] });
        }
    }, []); // eslint-disable-line react-hooks/exhaustive-deps

    useEffect(() => {
        if (!socket) return;

        const handlePluginUpdate = (updateData) => {
            if (updateData.plugin === "code_viewer" && updateData.data) {
                setState({
                    title: updateData.data.title || "",
                    note: updateData.data.note || "",
                    files: updateData.data.files || [],
                });
                setActiveIndex(0);
            }
        };

        socket.on("plugin_update", handlePluginUpdate);
        socket.emit("plugin_action", {
            plugin: "code_viewer",
            action: "code_viewer_state_request",
            payload: {},
        });

        return () => {
            socket.off("plugin_update", handlePluginUpdate);
        };
    }, [socket]);

    const files = state.files || [];
    const activeFile = files[activeIndex] || files[0];

    const lineCount = useMemo(() => {
        if (!activeFile?.code) return 0;
        return activeFile.code.split("\n").length;
    }, [activeFile]);

    const handleCopy = async () => {
        if (!activeFile?.code) return;
        try {
            await navigator.clipboard.writeText(activeFile.code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
        } catch (e) {
            // Clipboard API unavailable - silently ignore
        }
    };

    return (
        <div
            id="code_viewer"
            className={`absolute flex flex-col rounded-xl backdrop-blur-xl bg-black/40 border border-white/10 shadow-2xl overflow-hidden select-none transition-all duration-200
                ${activeDragElement === "code_viewer" ? "ring-2 ring-cyan-500 bg-cyan-500/10" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: "translate(-50%, -50%)",
                width: 620,
                maxHeight: "75vh",
                pointerEvents: "auto",
                zIndex: zIndex,
            }}
        >
            {/* Header Bar - Drag Handle */}
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, "code_viewer")}
                className="h-8 flex items-center justify-between px-2 border-b border-white/10 cursor-grab active:cursor-grabbing shrink-0"
            >
                <span className="text-xs font-bold tracking-widest text-cyan-400/70 flex items-center gap-2 uppercase truncate">
                    <Code2 size={14} className="shrink-0" />
                    <span className="truncate">{state.title || "CODE VIEWER"}</span>
                </span>
                <button
                    onClick={onClose}
                    className="text-gray-400 hover:text-red-400 hover:bg-red-500/20 p-1 rounded transition-colors shrink-0"
                >
                    <X size={14} />
                </button>
            </div>

            {files.length === 0 ? (
                <div className="flex-1 flex flex-col items-center justify-center gap-2 py-12 text-gray-500">
                    <FileCode size={28} className="opacity-40" />
                    <span className="text-xs">No code shown yet</span>
                </div>
            ) : (
                <>
                    {/* Note */}
                    {state.note && (
                        <div className="px-3 py-2 text-xs text-gray-300/80 border-b border-white/10 bg-white/5 shrink-0">
                            {state.note}
                        </div>
                    )}

                    {/* File Tabs */}
                    {files.length > 1 && (
                        <div className="flex items-center gap-1 px-2 pt-2 overflow-x-auto shrink-0 scrollbar-thin">
                            {files.map((f, i) => (
                                <button
                                    key={`${f.filename}-${i}`}
                                    onClick={() => setActiveIndex(i)}
                                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded-t-md text-xs whitespace-nowrap border-b-2 transition-colors
                                        ${i === activeIndex
                                            ? "bg-white/10 border-cyan-400 text-white"
                                            : "border-transparent text-gray-400 hover:text-gray-200 hover:bg-white/5"
                                        }`}
                                >
                                    <span
                                        className="w-2 h-2 rounded-full shrink-0"
                                        style={{ backgroundColor: languageColor(f.language) }}
                                    />
                                    {f.filename}
                                </button>
                            ))}
                        </div>
                    )}

                    {/* Code Toolbar */}
                    <div className="flex items-center justify-between px-3 py-1.5 bg-white/5 border-y border-white/10 shrink-0">
                        <div className="flex items-center gap-2 text-[11px] text-gray-400 font-mono">
                            <span
                                className="w-2 h-2 rounded-full"
                                style={{ backgroundColor: languageColor(activeFile?.language) }}
                            />
                            <span className="uppercase tracking-wide">{activeFile?.language || "plaintext"}</span>
                            <span className="opacity-50">· {lineCount} lines</span>
                        </div>
                        <button
                            onClick={handleCopy}
                            className="flex items-center gap-1 text-[11px] px-2 py-1 rounded text-gray-300 hover:text-white hover:bg-white/10 transition-colors"
                        >
                            {copied ? <Check size={12} className="text-green-400" /> : <Copy size={12} />}
                            {copied ? "Copied" : "Copy"}
                        </button>
                    </div>

                    {/* Code Area */}
                    <div className="flex-1 overflow-auto">
                        <SyntaxHighlighter
                            language={activeFile?.language || "plaintext"}
                            style={vscDarkPlus}
                            showLineNumbers
                            wrapLongLines={false}
                            customStyle={{
                                margin: 0,
                                padding: "12px",
                                background: "transparent",
                                fontSize: "12.5px",
                                minHeight: "100%",
                            }}
                            lineNumberStyle={{ opacity: 0.35, minWidth: "2.5em" }}
                        >
                            {activeFile?.code || ""}
                        </SyntaxHighlighter>
                    </div>
                </>
            )}
        </div>
    );
};

export default CodeViewerWindow;
