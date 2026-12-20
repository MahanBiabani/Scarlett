import React, { useState, useEffect } from 'react';
import { Save, Power } from 'lucide-react';

const MemoryPrompt = ({ onConfirm, onDeny, onCancel }) => {
    const [filename, setFilename] = useState('');

    useEffect(() => {
        const timestamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
        setFilename(`memory_${timestamp}`);
    }, []);

    return (
        <div className="scrim">
            <div className="dialog" role="dialog" aria-labelledby="memory-prompt-title">
                <h2 id="memory-prompt-title" className="dialog-title">Save this conversation?</h2>
                <p className="dialog-text">
                    It will be added to Scarlett's long-term memory before the app closes.
                </p>

                <label className="set-field">
                    <span className="set-label">File name</span>
                    <span className="field-suffix">
                        <input
                            type="text"
                            value={filename}
                            onChange={(e) => setFilename(e.target.value)}
                            className="field"
                            placeholder="Memory file name"
                        />
                        <span className="field-suffix-text">.txt</span>
                    </span>
                </label>

                <div className="dialog-stack">
                    <button onClick={() => onConfirm(filename)} className="btn btn-primary">
                        <Save size={16} />
                        Save and exit
                    </button>

                    <button onClick={onDeny} className="btn">
                        <Power size={16} />
                        Exit without saving
                    </button>

                    <button onClick={onCancel} className="btn btn-quiet">
                        Cancel
                    </button>
                </div>
            </div>
        </div>
    );
};

export default MemoryPrompt;
