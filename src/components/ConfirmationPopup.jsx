import React from 'react';

const ConfirmationPopup = ({ request, onConfirm, onDeny }) => {
    if (!request) return null;

    return (
        <div className="scrim">
            <div className="dialog dialog-wide" role="alertdialog" aria-labelledby="confirm-title">
                <h2 id="confirm-title" className="dialog-title">Scarlett wants to run a tool</h2>
                <p className="dialog-text">
                    Check what it is about to do. Nothing runs until you allow it.
                </p>

                <dl className="kv">
                    <dt>Tool</dt>
                    <dd className="mono">{request.tool}</dd>
                    <dt>Arguments</dt>
                    <dd>
                        <pre className="code">{JSON.stringify(request.args, null, 2)}</pre>
                    </dd>
                </dl>

                <div className="dialog-actions">
                    <button onClick={onDeny} className="btn">Deny</button>
                    <button onClick={onConfirm} className="btn btn-primary">Allow</button>
                </div>
            </div>
        </div>
    );
};

export default ConfirmationPopup;
