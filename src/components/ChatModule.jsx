import React, { useEffect, useRef } from 'react';

const messageKind = (sender) => {
    const name = String(sender || '').toLowerCase();
    if (name === 'system') return 'system';
    if (name === 'you' || name === 'user') return 'mine';
    return 'theirs';
};

const ChatModule = ({
    messages,
    inputValue,
    setInputValue,
    handleSend
}) => {
    const messagesEndRef = useRef(null);

    const scrollToBottom = () => {
        messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    };

    useEffect(() => {
        scrollToBottom();
    }, [messages]);

    return (
        <section id="chat" className="chat">
            <div className="chat-log">
                {messages.length === 0 && (
                    <p className="chat-empty">Nothing yet. Unmute the microphone and talk, or type a message below.</p>
                )}

                {messages.slice(-15).map((msg, i) => {
                    const kind = messageKind(msg.sender);

                    if (kind === 'system') {
                        return (
                            <p key={i} className="msg-system">
                                <time>{msg.time}</time>
                                <span dir="auto">{msg.text}</span>
                            </p>
                        );
                    }

                    return (
                        <article key={i} className={`msg msg-${kind}`}>
                            <header className="msg-meta">
                                <span className="msg-name">{msg.sender}</span>
                                <time className="msg-time">{msg.time}</time>
                            </header>
                            <p className="msg-text" dir="auto">{msg.text}</p>
                        </article>
                    );
                })}
                <div ref={messagesEndRef} />
            </div>

            <div className="chat-compose">
                <input
                    type="text"
                    dir="auto"
                    value={inputValue}
                    onChange={(e) => setInputValue(e.target.value)}
                    onKeyDown={handleSend}
                    placeholder="Message Scarlett"
                    aria-label="Message Scarlett"
                    className="field"
                />
            </div>
        </section>
    );
};

export default ChatModule;
