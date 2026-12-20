import React, { useState, useEffect, useMemo } from "react";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { vscDarkPlus } from "react-syntax-highlighter/dist/esm/styles/prism";
import { Code2, X, Copy, Check, FileCode } from "lucide-react";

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

    useEffect(() => {
        if (data && (data.files?.length || data.title || data.note)) {
            setState({ title: data.title || "", note: data.note || "", files: data.files || [] });
        }
    }, []);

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
        }
    };

    return (
        <div
            id="code_viewer"
            className={`win codeviewer${activeDragElement === "code_viewer" ? " is-dragging" : ""}`}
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
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, "code_viewer")}
                className="win-head"
            >
                <span className="win-title">
                    <Code2 size={14} />
                    <span className="win-title-text">{state.title || "Code"}</span>
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            {files.length === 0 ? (
                <div className="empty">
                    <FileCode size={28} />
                    <p>No code to show yet.</p>
                </div>
            ) : (
                <>
                    {state.note && (
                        <div className="code-note" dir="auto">
                            {state.note}
                        </div>
                    )}

                    {files.length > 1 && (
                        <div className="code-tabs" role="tablist">
                            {files.map((f, i) => (
                                <button
                                    key={`${f.filename}-${i}`}
                                    onClick={() => setActiveIndex(i)}
                                    role="tab"
                                    aria-selected={i === activeIndex}
                                    className={`code-tab${i === activeIndex ? " is-active" : ""}`}
                                >
                                    <span
                                        className="code-dot"
                                        style={{ backgroundColor: languageColor(f.language) }}
                                    />
                                    {f.filename}
                                </button>
                            ))}
                        </div>
                    )}

                    <div className="code-bar">
                        <div className="code-lang">
                            <span
                                className="code-dot"
                                style={{ backgroundColor: languageColor(activeFile?.language) }}
                            />
                            <span>{activeFile?.language || "plaintext"}</span>
                            <span className="code-lines">{lineCount} lines</span>
                        </div>
                        <button onClick={handleCopy} className="chip">
                            {copied ? <Check size={12} /> : <Copy size={12} />}
                            {copied ? "Copied" : "Copy"}
                        </button>
                    </div>

                    <div className="code-area">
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
