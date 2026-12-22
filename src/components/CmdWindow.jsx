import React, { useState, useRef, useEffect } from 'react';
import { Terminal, Folder, ChevronRight } from 'lucide-react';

const sanitizeHtml = (html) => {
    if (typeof html !== 'string') return '';
    const template = document.createElement('template');
    template.innerHTML = html;

    const walk = (node) => {
        Array.from(node.childNodes).forEach((child) => {
            if (child.nodeType === Node.ELEMENT_NODE) {
                const tag = child.tagName.toLowerCase();
                if (tag === 'script' || tag === 'iframe' || tag === 'object' || tag === 'embed' || tag === 'link' || tag === 'style') {
                    child.remove();
                    return;
                }
                Array.from(child.attributes).forEach((attr) => {
                    const name = attr.name.toLowerCase();
                    const value = attr.value.trim().toLowerCase();
                    if (name.startsWith('on')) {
                        child.removeAttribute(attr.name);
                    } else if ((name === 'href' || name === 'src') && (value.startsWith('javascript:') || value.startsWith('data:text/html'))) {
                        child.removeAttribute(attr.name);
                    }
                });
                walk(child);
            }
        });
    };
    walk(template.content);
    return template.innerHTML;
};

const CmdWindow = ({ socket, onClose }) => {
    const [input, setInput] = useState('');
    const [history, setHistory] = useState([]);
    const [isProcessing, setIsProcessing] = useState(false);
    const [currentDir, setCurrentDir] = useState('~');
    const [commandHistory, setCommandHistory] = useState([]);
    const [historyIndex, setHistoryIndex] = useState(-1);
    const inputRef = useRef(null);
    const historyEndRef = useRef(null);

    useEffect(() => {
        if (!socket) return;

        socket.on('cmd_output', (data) => {
            setHistory(prev => [...prev, {
                type: 'output',
                text: data.output,
                isHtml: data.isHtml || false,
                time: new Date().toLocaleTimeString()
            }]);
            setIsProcessing(false);

            if (data.current_dir) {
                setCurrentDir(data.current_dir);
            }
        });

        socket.on('cmd_error', (data) => {
            setHistory(prev => [...prev, {
                type: 'error',
                text: data.error,
                time: new Date().toLocaleTimeString()
            }]);
            setIsProcessing(false);
        });

        socket.on('cmd_clear', () => {
            setHistory([]);
            setIsProcessing(false);
        });

        socket.emit('get_cmd_status');

        return () => {
            socket.off('cmd_output');
            socket.off('cmd_error');
            socket.off('cmd_clear');
        };
    }, [socket]);

    useEffect(() => {
        historyEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }, [history]);

    useEffect(() => {
        inputRef.current?.focus();
    }, []);

    const executeCommand = (cmd) => {
        if (!cmd.trim() || isProcessing) return;

        if (cmd.trim().toLowerCase() === 'clear') {
            setHistory([]);
            setInput('');
            return;
        }

        setCommandHistory(prev => [...prev, cmd]);
        setHistoryIndex(-1);

        setHistory(prev => [...prev, {
            type: 'command',
            text: `${currentDir} ❯ ${cmd}`,
            time: new Date().toLocaleTimeString()
        }]);

        setIsProcessing(true);
        socket.emit('execute_cmd', { command: cmd });
        setInput('');
    };

    const handleExecute = (e) => {
        if (e.key === 'Enter') {
            executeCommand(input);
        }
    };

    const handleKeyDown = (e) => {
        if (e.key === 'ArrowUp') {
            e.preventDefault();
            if (commandHistory.length > 0) {
                const newIndex = historyIndex === -1
                    ? commandHistory.length - 1
                    : Math.max(0, historyIndex - 1);
                setHistoryIndex(newIndex);
                setInput(commandHistory[newIndex]);
            }
        } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            if (historyIndex >= 0) {
                const newIndex = historyIndex + 1;
                if (newIndex >= commandHistory.length) {
                    setHistoryIndex(-1);
                    setInput('');
                } else {
                    setHistoryIndex(newIndex);
                    setInput(commandHistory[newIndex]);
                }
            }
        } else if (e.key === 'Tab') {
            e.preventDefault();
            if (input.trim()) {
                socket.emit('autocomplete_cmd', { partial: input });
            }
        }
    };

    const clearTerminal = () => {
        setHistory([]);
    };

    const quickCommands = [
        { cmd: 'help', label: 'Help' },
        { cmd: 'ls', label: 'List files' },
        { cmd: 'pwd', label: 'Current dir' },
        { cmd: 'clear', label: 'Clear' },
        { cmd: 'status', label: 'Status' },
    ];

    return (
        <div className="term">
            <div className="term-head">
                <div className="term-title">
                    <Terminal size={14} />
                    <span className="term-name">Terminal</span>
                    <span className="term-cwd" title={currentDir}>{currentDir}</span>
                    {isProcessing && <span className="term-busy">Running</span>}
                </div>
                <div className="term-quick">
                    {quickCommands.map((qc, i) => (
                        <button
                            key={i}
                            onClick={() => qc.cmd === 'clear' ? clearTerminal() : executeCommand(qc.cmd)}
                            disabled={isProcessing}
                            className="chip"
                        >
                            {qc.label}
                        </button>
                    ))}
                </div>
            </div>

            <div className="term-scroll" onClick={() => inputRef.current?.focus()}>
                <div className="term-intro">
                    <div>Scarlett terminal 2.0</div>
                    <div>Type <b>help</b> to see the available commands.</div>
                    <div className="term-intro-dir">Working in {currentDir}</div>
                </div>

                {history.map((entry, i) => (
                    <div key={i} className="term-entry">
                        {entry.type === 'command' ? (
                            <div className="term-cmd">
                                <ChevronRight size={12} />
                                <span className="term-time">{entry.time}</span>
                                <span className="term-cmd-text">{entry.text}</span>
                            </div>
                        ) : entry.type === 'error' ? (
                            <div className="term-out term-err">
                                <pre>{entry.text}</pre>
                            </div>
                        ) : (
                            <div className="term-out">
                                {entry.isHtml ? (
                                    <div
                                        className="term-html"
                                        dangerouslySetInnerHTML={{ __html: sanitizeHtml(entry.text) }}
                                    />
                                ) : (
                                    <pre>{entry.text}</pre>
                                )}
                            </div>
                        )}
                    </div>
                ))}

                {isProcessing && (
                    <div className="term-running">Executing…</div>
                )}

                <div ref={historyEndRef} />
            </div>

            <div className="term-prompt">
                <Folder size={14} />
                <span className="term-prompt-dir" title={currentDir}>{currentDir}</span>
                <span className="term-prompt-mark">❯</span>
                <input
                    ref={inputRef}
                    type="text"
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                        handleKeyDown(e);
                        if (e.key === 'Enter') handleExecute(e);
                    }}
                    className="term-input"
                    placeholder="Type a command"
                    disabled={isProcessing}
                    spellCheck={false}
                    autoComplete="off"
                    aria-label="Terminal command"
                />
            </div>
        </div>
    );
};

export default CmdWindow;
