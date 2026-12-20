import React, { useMemo, useState, useEffect, useRef } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls, Center, Stage } from '@react-three/drei';
import * as THREE from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader';
import { Printer, Box, X } from 'lucide-react';

const GeometryModel = ({ geometry }) => {
    return (
        <mesh geometry={geometry} castShadow receiveShadow>
            <meshStandardMaterial color="#d9cfc9" roughness={0.35} metalness={0.7} />
        </mesh>
    );
};

const LoadingCube = () => {
    const meshRef = useRef();
    useFrame((state, delta) => {
        if (meshRef.current) {
            meshRef.current.rotation.x += delta;
            meshRef.current.rotation.y += delta;
        }
    });
    return (
        <mesh ref={meshRef}>
            <boxGeometry args={[10, 10, 10]} />
            <meshStandardMaterial wireframe color="#f0584f" transparent opacity={0.5} />
        </mesh>
    );
};

const CadWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const cadData = data.cadData;
    const thoughts = data.cadThoughts || '';
    const retryInfo = data.cadRetryInfo || {};

    const [isIterating, setIsIterating] = useState(false);
    const [prompt, setPrompt] = useState("");
    const [isSending, setIsSending] = useState(false);
    const thoughtsEndRef = useRef(null);

    useEffect(() => {
        if (cadData) console.log("CadWindow Data:", cadData.format);
    }, [cadData]);

    useEffect(() => {
        if (thoughtsEndRef.current) {
            thoughtsEndRef.current.scrollIntoView({ behavior: 'smooth' });
        }
    }, [thoughts]);

    const geometry = useMemo(() => {
        if (!cadData || cadData.format !== 'stl' || !cadData.data) return null;

        try {
            const byteCharacters = atob(cadData.data);
            const byteNumbers = new Array(byteCharacters.length);
            for (let i = 0; i < byteCharacters.length; i++) {
                byteNumbers[i] = byteCharacters.charCodeAt(i);
            }
            const byteArray = new Uint8Array(byteNumbers);

            const loader = new STLLoader();
            const geom = loader.parse(byteArray.buffer);
            geom.center();
            return geom;
        } catch (e) {
            console.error("Failed to decode/parse STL:", e);
            return null;
        }
    }, [cadData]);

    const handleGenerate = () => {
        if (!prompt.trim()) return;
        setIsSending(true);
        if (socket) {
            socket.emit('generate_cad', { prompt });
        } else {
            console.error("Socket not available in CadWindow");
        }
        setPrompt("");

        setTimeout(() => setIsSending(false), 2000);
    };

    const handleIterate = () => {
        if (!prompt.trim()) return;
        setIsSending(true);

        if (socket) {
            socket.emit('iterate_cad', { prompt });
        } else {
            console.error("Socket not available in CadWindow");
        }

        setIsIterating(false);
        setPrompt("");
        setIsSending(false);
    };

    return (
        <div
            id="cad"
            className={`win${activeDragElement === "cad" ? " is-dragging" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: "translate(-50%, -50%)",
                width: 400,
                height: 400,
                pointerEvents: 'auto',
                zIndex: zIndex
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'cad')}
                className="win-head"
            >
                <span className="win-title">
                    <Box size={14} />
                    CAD
                </span>
                <button onClick={onClose} className="icon-btn" aria-label="Close">
                    <X size={16} />
                </button>
            </div>

            <div className="cad-stage">
                <div className="cad-tools">
                    <button onClick={() => setIsIterating(true)} className="chip">
                        Refine
                    </button>
                    <button
                        onClick={() => {
                            if (socket) socket.emit('request_print_window');
                        }}
                        className="chip"
                    >
                        <Printer size={12} /> Print
                    </button>
                </div>

                {(isIterating || (!cadData && cadData?.format !== 'loading')) && (
                    <div className={`cad-overlay${!cadData ? ' is-solid' : ''}`}>
                        <div className="cad-prompt">
                            <h4 className="cad-prompt-title">
                                {!cadData ? "New design" : "Refine design"}
                            </h4>
                            <textarea
                                value={prompt}
                                onChange={(e) => setPrompt(e.target.value)}
                                placeholder={!cadData ? "Describe what you want to make" : "For example: make the wheels bigger"}
                                className="field cad-textarea"
                                autoFocus
                                dir="auto"
                                onKeyDown={(e) => {
                                    if (e.key === 'Enter' && !e.shiftKey) {
                                        e.preventDefault();
                                        !cadData ? handleGenerate() : handleIterate();
                                    }
                                }}
                            />
                            <div className="cad-prompt-actions">
                                {cadData && (
                                    <button
                                        onClick={() => setIsIterating(false)}
                                        className="btn btn-quiet"
                                    >
                                        Cancel
                                    </button>
                                )}
                                <button
                                    onClick={!cadData ? handleGenerate : handleIterate}
                                    disabled={isSending}
                                    className="btn btn-primary"
                                >
                                    {isSending ? "Generating…" : (!cadData ? "Generate" : "Update")}
                                </button>
                            </div>
                        </div>
                    </div>
                )}

                <Canvas shadows camera={{ position: [4, 4, 4], fov: 45 }}>
                    <color attach="background" args={['#120e0f']} />

                    <Stage environment="city" intensity={0.5}>
                        {cadData?.format === 'loading' ? (
                            <LoadingCube />
                        ) : (
                            geometry && (
                                <Center>
                                    <GeometryModel geometry={geometry} />
                                </Center>
                            )
                        )}
                    </Stage>

                    <OrbitControls autoRotate={!isIterating} autoRotateSpeed={1} makeDefault />
                </Canvas>

                {cadData?.format === 'loading' && (
                    <div className="cad-thoughts">
                        <div className="cad-thoughts-head">
                            <h4>Designing…</h4>
                            {retryInfo.attempt && (
                                <span className={`tag${retryInfo.error ? ' tag-warn' : ''}`}>
                                    Attempt {retryInfo.attempt}/{retryInfo.maxAttempts || 3}
                                </span>
                            )}
                        </div>
                        {retryInfo.error && (
                            <div className="notice notice-error">
                                <b>Error:</b> {retryInfo.error}
                            </div>
                        )}
                        <div className="cad-thoughts-text">
                            {thoughts}
                            <div ref={thoughtsEndRef} />
                        </div>
                    </div>
                )}

                <div className="cad-format">
                    {cadData?.format || "ready"}
                </div>
            </div>
        </div>
    );
};

CadWindow.pluginMeta = {
    label: "CAD Agent",
    icon: Box,
};

export default CadWindow;
