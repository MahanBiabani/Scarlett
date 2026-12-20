import React, { useEffect, useState } from 'react';
import { User } from 'lucide-react';

const AuthLock = ({ socket, onAuthenticated, onAnimationComplete }) => {
    const [frameSrc, setFrameSrc] = useState(null);
    const [message, setMessage] = useState("Starting face check…");
    const [isUnlocking, setIsUnlocking] = useState(false);

    useEffect(() => {
        if (!socket) return;

        const handleAuthStatus = (data) => {
            console.log("Auth Status:", data);
            if (data.authenticated && !isUnlocking) {
                setIsUnlocking(true);
                setMessage("Welcome back.");

                setTimeout(() => {
                    onAuthenticated(true);
                }, 2000);
            } else if (!data.authenticated && !isUnlocking) {
                setMessage("Look at the camera to unlock.");
            }
        };

        const handleAuthFrame = (data) => {
            setFrameSrc(`data:image/jpeg;base64,${data.image}`);
        };

        socket.on('auth_status', handleAuthStatus);
        socket.on('auth_frame', handleAuthFrame);

        return () => {
            socket.off('auth_status', handleAuthStatus);
            socket.off('auth_frame', handleAuthFrame);
        };
    }, [socket, onAuthenticated, onAnimationComplete, isUnlocking]);

    return (
        <div className={`lock${isUnlocking ? ' is-unlocking' : ''}`}>
            <div className="lock-panel">
                <div className="lock-feed">
                    {frameSrc ? (
                        <img src={frameSrc} alt="Camera preview" />
                    ) : (
                        <User size={56} />
                    )}
                </div>
                <h2 className="lock-title">{isUnlocking ? 'Unlocked' : 'Locked'}</h2>
                <p className="lock-message">{message}</p>
            </div>
        </div>
    );
};

export default AuthLock;
