import React, { useEffect, useState, useRef } from 'react';
import io from 'socket.io-client';

import Visualizer from './components/Visualizer';
import TopAudioBar from './components/TopAudioBar';
import ChatModule from './components/ChatModule';
import ToolsModule from './components/ToolsModule';
import CmdWindow from './components/CmdWindow';
import AuthLock from './components/AuthLock';
import SettingsWindow from './components/SettingsWindow';
import ConfirmationPopup from './components/ConfirmationPopup';
import TimerHUD from './components/TimerHUD';

import { UI_PLUGINS, PLUGIN_META } from './pluginRegistry';

import { Minus, Square, X } from 'lucide-react';
import { FilesetResolver, HandLandmarker } from '@mediapipe/tasks-vision';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000';
const socket = io(BACKEND_URL);
const { ipcRenderer } = window.require('electron');

function App() {
    const [status, setStatus] = useState('Disconnected');
    const [socketConnected, setSocketConnected] = useState(socket.connected);
    const [isAuthenticated, setIsAuthenticated] = useState(false);
    const [isLockScreenVisible, setIsLockScreenVisible] = useState(true);
    const [faceAuthEnabled, setFaceAuthEnabled] = useState(() => localStorage.getItem('face_auth_enabled') === 'true');

    const [isConnected, setIsConnected] = useState(true);
    const [isMuted, setIsMuted] = useState(true);
    const [isVideoOn, setIsVideoOn] = useState(false);
    const [messages, setMessages] = useState([]);
    const [inputValue, setInputValue] = useState('');
    const [currentProject, setCurrentProject] = useState('default');
    const [currentTime, setCurrentTime] = useState(new Date());

    const [aiAudioData, setAiAudioData] = useState(new Array(64).fill(0));
    const [micAudioData, setMicAudioData] = useState(new Array(32).fill(0));
    const [fps, setFps] = useState(0);

    const [micDevices, setMicDevices] = useState([]);
    const [speakerDevices, setSpeakerDevices] = useState([]);
    const [webcamDevices, setWebcamDevices] = useState([]);

    const [selectedMicId, setSelectedMicId] = useState(() => localStorage.getItem('selectedMicId') || '');
    const [selectedSpeakerId, setSelectedSpeakerId] = useState(() => localStorage.getItem('selectedSpeakerId') || '');
    const [selectedWebcamId, setSelectedWebcamId] = useState(() => localStorage.getItem('selectedWebcamId') || '');
    const [showSettings, setShowSettings] = useState(false);
    const [pendingDeviceSettings, setPendingDeviceSettings] = useState(null);

    const [activeWindows, setActiveWindows] = useState({});

    const [toolbarPluginIds, setToolbarPluginIds] = useState(() => {
        try {
            const saved = JSON.parse(localStorage.getItem('toolbar_plugins'));
            if (Array.isArray(saved) && saved.length > 0) {
                return saved.filter(id => UI_PLUGINS[id]);
            }
        } catch (e) { }
        return [];
    });

    useEffect(() => {
        localStorage.setItem('toolbar_plugins', JSON.stringify(toolbarPluginIds));
    }, [toolbarPluginIds]);

    const toolbarPluginMeta = PLUGIN_META.filter(p => toolbarPluginIds.includes(p.id));

    const [pendingToolConfirmation, setPendingToolConfirmation] = useState(null);

    const [isModularMode, setIsModularMode] = useState(false);
    const [elementPositions, setElementPositions] = useState({
        video: { x: 40, y: 80 },
        visualizer: { x: window.innerWidth / 2, y: window.innerHeight / 2 - 150 },
        chat: { x: window.innerWidth / 2, y: window.innerHeight / 2 + 100 },
        tools: { x: 60, y: window.innerHeight / 2 },
        cmd: { x: 280, y: window.innerHeight / 2 }
    });

    const [elementSizes, setElementSizes] = useState({
        visualizer: { w: 550, h: 350 },
        chat: { w: 550, h: 220 },
        tools: { w: 500, h: 80 },
        cmd: { w: 550, h: 220 },
    });

    const [activeDragElement, setActiveDragElement] = useState(null);
    const [zIndexOrder, setZIndexOrder] = useState(['cmd', 'visualizer', 'chat', 'tools']);

    const isHandTrackingEnabledRef = useRef(false);
    const cursorSensitivityRef = useRef(2.0);
    const isCameraFlippedRef = useRef(false);
    const handLandmarkerRef = useRef(null);
    const isVideoOnRef = useRef(false);
    const isModularModeRef = useRef(false);
    const elementPositionsRef = useRef(elementPositions);
    const activeDragElementRef = useRef(null);
    const lastActiveDragElementRef = useRef(null);
    const lastCursorPosRef = useRef({ x: 0, y: 0 });
    const lastWristPosRef = useRef({ x: 0, y: 0 });
    const smoothedCursorPosRef = useRef({ x: 0, y: 0 });
    const snapStateRef = useRef({ isSnapped: false, element: null, snapPos: { x: 0, y: 0 } });
    const dragOffsetRef = useRef({ x: 0, y: 0 });
    const isDraggingRef = useRef(false);
    const audioContextRef = useRef(null);
    const analyserRef = useRef(null);
    const sourceRef = useRef(null);
    const animationFrameRef = useRef(null);
    const videoRef = useRef(null);
    const canvasRef = useRef(null);
    const transmissionCanvasRef = useRef(null);
    const lastFrameTimeRef = useRef(0);
    const frameCountRef = useRef(0);
    const lastVideoTimeRef = useRef(-1);
    const [cursorPos, setCursorPos] = useState({ x: 0, y: 0 });
    const [isPinching, setIsPinching] = useState(false);
    const [isHandTrackingEnabled, setIsHandTrackingEnabled] = useState(false);
    const [cursorSensitivity, setCursorSensitivity] = useState(2.0);
    const [isCameraFlipped, setIsCameraFlipped] = useState(false);
    const hasAutoConnectedRef = useRef(false);
    const hasClosedRef = useRef(false);

    useEffect(() => {
        elementPositionsRef.current = elementPositions;
        isHandTrackingEnabledRef.current = isHandTrackingEnabled;
        cursorSensitivityRef.current = cursorSensitivity;
        isCameraFlippedRef.current = isCameraFlipped;
    }, [elementPositions, isHandTrackingEnabled, cursorSensitivity, isCameraFlipped]);

    useEffect(() => {
        const centerElements = () => {
            const width = window.innerWidth;
            const height = window.innerHeight;
            const toolsLeftX = 60;
            const toolsCenterY = height / 2;
            const gap = 20;
            let vizH = 400, chatH = 250;
            const topBarHeight = 60;
            const totalNeeded = topBarHeight + vizH + gap + chatH + gap + 140;

            if (height < totalNeeded) {
                const available = height - topBarHeight - 140 - (gap * 2);
                vizH = available * 0.6;
                chatH = available * 0.4;
            }

            const vizY = topBarHeight + (vizH / 2);
            const chatY = topBarHeight + vizH + gap;

            setElementSizes(prev => ({
                ...prev,
                visualizer: { w: Math.min(600, width * 0.8), h: vizH },
                chat: { w: Math.min(600, width * 0.9), h: chatH }
            }));

            setElementPositions(prev => ({
                ...prev,
                visualizer: { x: width / 2, y: vizY },
                chat: { x: width / 2, y: chatY },
                tools: { x: toolsLeftX, y: toolsCenterY }
            }));
        };

        centerElements();
        window.addEventListener('resize', centerElements);
        return () => window.removeEventListener('resize', centerElements);
    }, []);

    const openWindow = (pluginName, data = {}) => {
        setActiveWindows(prev => ({
            ...prev,
            [pluginName]: typeof data === 'function' ? data(prev[pluginName]) : data,
        }));
        const size = { w: 400, h: 400 };
        const clamped = {
            x: Math.max(size.w / 2 + 10, Math.min(window.innerWidth - size.w / 2 - 10, window.innerWidth / 2)),
            y: Math.max(size.h / 2 + 10 + 60, Math.min(window.innerHeight - size.h / 2 - 10, window.innerHeight / 2))
        };
        setElementPositions(prev => prev[pluginName] ? prev : { ...prev, [pluginName]: clamped });
        setZIndexOrder(prev => prev.includes(pluginName) ? prev : [...prev, pluginName]);
    };

    const deviceCache = useRef({});

    const closeWindow = (pluginName) => {
        setActiveWindows(prev => { const n = { ...prev }; delete n[pluginName]; return n; });
    };

    const updateWindowData = (pluginName, data) => {
        setActiveWindows(prev => ({ ...prev, [pluginName]: { ...prev[pluginName], ...data } }));
    };

    const togglePlugin = (pluginName) => {
        if (activeWindows[pluginName] !== undefined) {
            closeWindow(pluginName);
        } else {
            openWindow(pluginName, deviceCache.current[pluginName] || {});
        }
    };

    const getZIndex = (id) => {
        const baseZ = 30;
        const index = zIndexOrder.indexOf(id);
        return baseZ + (index >= 0 ? index : 0);
    };

    const bringToFront = (id) => {
        setZIndexOrder(prev => {
            const filtered = prev.filter(el => el !== id);
            return [...filtered, id];
        });
    };

    const addMessage = (sender, text) => setMessages(prev => [...prev, { sender, text, time: new Date().toLocaleTimeString() }]);

    const startMicVisualizer = async (deviceId) => {
        stopMicVisualizer();
        try {
            const stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    deviceId: { exact: deviceId },
                    autoGainControl: false,
                    noiseSuppression: false,
                    echoCancellation: false,
                },
            });
            audioContextRef.current = new (window.AudioContext || window.webkitAudioContext)();
            analyserRef.current = audioContextRef.current.createAnalyser();
            analyserRef.current.fftSize = 64;
            sourceRef.current = audioContextRef.current.createMediaStreamSource(stream);
            sourceRef.current.connect(analyserRef.current);

            const updateMicData = () => {
                if (!analyserRef.current) return;
                const dataArray = new Uint8Array(analyserRef.current.frequencyBinCount);
                analyserRef.current.getByteFrequencyData(dataArray);
                setMicAudioData(Array.from(dataArray));
                animationFrameRef.current = requestAnimationFrame(updateMicData);
            };
            updateMicData();
        } catch (err) { console.error("Error accessing microphone:", err); }
    };

    const stopMicVisualizer = () => {
        if (animationFrameRef.current) cancelAnimationFrame(animationFrameRef.current);
        if (sourceRef.current) sourceRef.current.disconnect();
        if (audioContextRef.current) audioContextRef.current.close();
    };

    const startVideo = async () => {
        try {
            const constraints = { video: { width: { ideal: 1920 }, height: { ideal: 1080 }, aspectRatio: 16 / 9 } };
            if (selectedWebcamId) constraints.video.deviceId = { exact: selectedWebcamId };
            const stream = await navigator.mediaDevices.getUserMedia(constraints);
            if (videoRef.current) { videoRef.current.srcObject = stream; videoRef.current.play(); }
            if (!transmissionCanvasRef.current) {
                transmissionCanvasRef.current = document.createElement('canvas');
                transmissionCanvasRef.current.width = 640; transmissionCanvasRef.current.height = 360;
            }
            setIsVideoOn(true); isVideoOnRef.current = true;
            requestAnimationFrame(predictWebcam);
        } catch (err) { console.error("Error accessing camera:", err); }
    };

    const stopVideo = () => {
        if (videoRef.current && videoRef.current.srcObject) {
            videoRef.current.srcObject.getTracks().forEach(track => track.stop());
            videoRef.current.srcObject = null;
        }
        setIsVideoOn(false); isVideoOnRef.current = false; setFps(0);
    };

    const toggleVideo = () => { isVideoOn ? stopVideo() : startVideo(); };

    const drawSkeleton = (ctx, landmarks) => {
        ctx.strokeStyle = '#00FFFF'; ctx.lineWidth = 2;
        const connections = HandLandmarker.HAND_CONNECTIONS;
        for (const connection of connections) {
            const start = landmarks[connection.start]; const end = landmarks[connection.end];
            ctx.beginPath();
            ctx.moveTo(start.x * canvasRef.current.width, start.y * canvasRef.current.height);
            ctx.lineTo(end.x * canvasRef.current.width, end.y * canvasRef.current.height);
            ctx.stroke();
        }
    };

    const predictWebcam = () => {
        if (!videoRef.current || !canvasRef.current || !isVideoOnRef.current) return;
        if (videoRef.current.readyState < 2 || videoRef.current.videoWidth === 0) {
            requestAnimationFrame(predictWebcam); return;
        }
        const ctx = canvasRef.current.getContext('2d');
        if (canvasRef.current.width !== videoRef.current.videoWidth) {
            canvasRef.current.width = videoRef.current.videoWidth;
            canvasRef.current.height = videoRef.current.videoHeight;
        }
        ctx.drawImage(videoRef.current, 0, 0, canvasRef.current.width, canvasRef.current.height);

        if (isConnected && frameCountRef.current % 5 === 0) {
            const transCanvas = transmissionCanvasRef.current;
            if (transCanvas) {
                transCanvas.getContext('2d').drawImage(videoRef.current, 0, 0, transCanvas.width, transCanvas.height);
                transCanvas.toBlob((blob) => { if (blob) socket.emit('video_frame', { image: blob }); }, 'image/jpeg', 0.6);
            }
        }

        if (isHandTrackingEnabledRef.current && handLandmarkerRef.current && videoRef.current.currentTime !== lastVideoTimeRef.current) {
        }

        const now = performance.now();
        frameCountRef.current++;
        if (now - lastFrameTimeRef.current >= 1000) {
            setFps(frameCountRef.current); frameCountRef.current = 0; lastFrameTimeRef.current = now;
        }
        if (isVideoOnRef.current) requestAnimationFrame(predictWebcam);
    };

    useEffect(() => {
        const timer = setInterval(() => setCurrentTime(new Date()), 1000);

        socket.on('connect', () => { setStatus('Connected'); setSocketConnected(true); socket.emit('get_settings'); });
        socket.on('disconnect', () => { setStatus('Disconnected'); setSocketConnected(false); });
        socket.on('status', (data) => {
            addMessage('System', data.msg);
            if (data.msg === 'Scarlett Started') setStatus('Model Connected');
            else if (data.msg === 'Scarlett Stopped') setStatus('Connected');
        });
        socket.on('audio_data', (data) => setAiAudioData(data.data));
        socket.on('auth_status', (data) => {
            setIsAuthenticated(data.authenticated);
            if (!data.authenticated) setIsLockScreenVisible(true);
        });
        socket.on('settings', (settings) => {
            console.log("[Settings] Received:", settings);
            if (settings && typeof settings.face_auth_enabled !== 'undefined') {
                setFaceAuthEnabled(settings.face_auth_enabled);
                localStorage.setItem('face_auth_enabled', settings.face_auth_enabled);
            }
            if (typeof settings.camera_flipped !== 'undefined') {
                setIsCameraFlipped(settings.camera_flipped);
            }

            if (typeof settings.cursor_sensitivity !== 'undefined') {
                setCursorSensitivity(settings.cursor_sensitivity);
            }

            if (settings.face_auth_enabled === false) {
                setIsAuthenticated(true);
                setIsLockScreenVisible(false);
            }
            setPendingDeviceSettings(settings);
        });
        socket.on('error', (data) => addMessage('System', `Error: ${data.msg}`));

        socket.on('open_plugin', (data) => openWindow(data.plugin, data.payload || {}));
        socket.on('device_list', (data) => {
            deviceCache.current[data.plugin] = { devices: data.devices };
            setActiveWindows(prev => prev[data.plugin] === undefined ? prev
                : { ...prev, [data.plugin]: { ...prev[data.plugin], devices: data.devices } });
        });
        socket.on('plugin_update', (data) => updateWindowData(data.plugin, data.data || {}));

        socket.on('open_music_window', () => openWindow('music'));
        socket.on('open_chess_window', () => openWindow('chess'));
        socket.on('request_print_window', () => openWindow('printer'));
        socket.on('cad_data', (data) => openWindow('cad', { cadData: data, cadThoughts: '' }));
        socket.on('cad_thought', (data) => updateWindowData('cad', { cadThoughts: data.text }));
        socket.on('cad_status', (data) => {
            if (data.status === 'generating' || data.status === 'retrying') openWindow('cad', { cadData: { format: 'loading' }, cadRetryInfo: data });
            else if (data.status === 'failed') updateWindowData('cad', { cadRetryInfo: data });
        });

        socket.on('browser_frame', (data) => {
            openWindow('browser', (cur = {}) => ({
                image: data.image || cur.image,
                logs: data.log ? [...(cur.logs || []), data.log].slice(-50) : (cur.logs || []),
                hitl: data.hitl ?? false,
            }));
        });

        socket.on('transcription', (data) => {
            setMessages(prev => {
                const lastMsg = prev[prev.length - 1];
                if (lastMsg && lastMsg.sender === data.sender) return [...prev.slice(0, -1), { ...lastMsg, text: lastMsg.text + data.text }];
                else return [...prev, { sender: data.sender, text: data.text, time: new Date().toLocaleTimeString() }];
            });
        });
        socket.on('tool_confirmation_request', (data) => setPendingToolConfirmation(data));
        socket.on('project_update', (data) => { setCurrentProject(data.project); addMessage('System', `Switched to project: ${data.project}`); });
        socket.on('memory_saved', () => finishClose());

        navigator.mediaDevices.enumerateDevices().then(devs => {
            const audioInputs = devs.filter(d => d.kind === 'audioinput');
            const audioOutputs = devs.filter(d => d.kind === 'audiooutput');
            const videoInputs = devs.filter(d => d.kind === 'videoinput');
            setMicDevices(audioInputs); setSpeakerDevices(audioOutputs); setWebcamDevices(videoInputs);

            const savedMicId = localStorage.getItem('selectedMicId');
            if (savedMicId && audioInputs.some(d => d.deviceId === savedMicId)) setSelectedMicId(savedMicId);
            else if (audioInputs.length > 0) setSelectedMicId(audioInputs[0].deviceId);

            const savedSpeakerId = localStorage.getItem('selectedSpeakerId');
            if (savedSpeakerId && audioOutputs.some(d => d.deviceId === savedSpeakerId)) setSelectedSpeakerId(savedSpeakerId);
            else if (audioOutputs.length > 0) setSelectedSpeakerId(audioOutputs[0].deviceId);

            const savedWebcamId = localStorage.getItem('selectedWebcamId');
            if (savedWebcamId && videoInputs.some(d => d.deviceId === savedWebcamId)) setSelectedWebcamId(savedWebcamId);
            else if (videoInputs.length > 0) setSelectedWebcamId(videoInputs[0].deviceId);
        });

        const initHandLandmarker = async () => {
            try {
                const response = await fetch('/hand_landmarker.task');
                if (!response.ok) throw new Error('Model fetch failed');
                const vision = await FilesetResolver.forVisionTasks("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0/wasm");
                handLandmarkerRef.current = await HandLandmarker.createFromOptions(vision, {
                    baseOptions: { modelAssetPath: `/hand_landmarker.task`, delegate: "GPU" },
                    runningMode: "VIDEO", numHands: 1
                });
            } catch (error) { console.error("HandLandmarker Error:", error); }
        };
        initHandLandmarker();

        return () => {
            clearInterval(timer);
            socket.off('connect'); socket.off('disconnect'); socket.off('status'); socket.off('audio_data');
            socket.off('auth_status'); socket.off('settings'); socket.off('error'); socket.off('open_plugin');
            socket.off('plugin_update'); socket.off('device_list'); socket.off('open_music_window'); socket.off('open_chess_window');
            socket.off('request_print_window'); socket.off('cad_data'); socket.off('cad_thought'); socket.off('cad_status');
            socket.off('browser_frame'); socket.off('transcription'); socket.off('tool_confirmation_request');
            socket.off('project_update'); socket.off('memory_saved');
            stopMicVisualizer(); stopVideo();
        };
    }, []);

    useEffect(() => {
        if (!pendingDeviceSettings) return;
        if (pendingDeviceSettings.selected_mic) {
            const foundMic = micDevices.find(d => d.label === pendingDeviceSettings.selected_mic);
            if (foundMic) setSelectedMicId(foundMic.deviceId);
        }
        if (pendingDeviceSettings.selected_speaker) {
            const foundSpk = speakerDevices.find(d => d.label === pendingDeviceSettings.selected_speaker);
            if (foundSpk) setSelectedSpeakerId(foundSpk.deviceId);
        }
        if (pendingDeviceSettings.selected_webcam) {
            const foundCam = webcamDevices.find(d => d.label === pendingDeviceSettings.selected_webcam);
            if (foundCam) setSelectedWebcamId(foundCam.deviceId);
        }
    }, [pendingDeviceSettings, micDevices, speakerDevices, webcamDevices]);

    useEffect(() => {
        if (socket.connected) { setStatus('Connected'); socket.emit('get_settings'); }
    }, []);

    useEffect(() => { if (selectedMicId) { localStorage.setItem('selectedMicId', selectedMicId); startMicVisualizer(selectedMicId); } }, [selectedMicId]);
    useEffect(() => { if (selectedSpeakerId) localStorage.setItem('selectedSpeakerId', selectedSpeakerId); }, [selectedSpeakerId]);
    useEffect(() => { if (selectedWebcamId) localStorage.setItem('selectedWebcamId', selectedWebcamId); }, [selectedWebcamId]);

    useEffect(() => {
        if (!(isConnected && isAuthenticated && socketConnected && micDevices.length > 0)) return;
        if (hasAutoConnectedRef.current) return;

        const timer = setTimeout(() => {
            hasAutoConnectedRef.current = true;
            socket.emit('discover_light'); socket.emit('discover_door'); socket.emit('discover_printers');

            const index = micDevices.findIndex(d => d.deviceId === selectedMicId);
            const queryDevice = micDevices.find(d => d.deviceId === selectedMicId);
            const deviceName = queryDevice ? queryDevice.label : null;
            setStatus('Connecting...');
            socket.emit('start_audio', { device_index: index >= 0 ? index : null, device_name: deviceName, muted: isMuted });
        }, 500);

        return () => clearTimeout(timer);
    }, [isConnected, isAuthenticated, socketConnected, micDevices, selectedMicId, isMuted]);

    const handleMinimize = () => ipcRenderer.send('window-minimize');
    const handleMaximize = () => ipcRenderer.send('window-maximize');

    const finishClose = () => {
        if (hasClosedRef.current) return;
        hasClosedRef.current = true;
        const doClose = () => ipcRenderer.send('window-close');
        if (socket.connected) {
            socket.emit('shutdown', {}, (ack) => doClose());
            setTimeout(doClose, 500);
        } else {
            doClose();
        }
    };

    const handleCloseRequest = () => finishClose();

    const resolveToolConfirmation = (confirmed) => {
        if (!pendingToolConfirmation) return;
        socket.emit('confirm_tool', { id: pendingToolConfirmation.id, confirmed });
        setPendingToolConfirmation(null);
    };

    const handleFileUpload = (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
            socket.emit('upload_memory_file', { filename: file.name, content: reader.result });
            addMessage('System', `Uploaded memory file: ${file.name}`);
        };
        reader.onerror = () => addMessage('System', `Failed to read file: ${file.name}`);
        reader.readAsText(file);
        e.target.value = '';
    };

    const handleMouseDown = (e, id) => {
        const fixedElements = ['visualizer', 'chat', 'video', 'tools'];
        if (fixedElements.includes(id)) return;
        bringToFront(id);
        const tagName = e.target.tagName.toLowerCase();
        if (tagName === 'input' || tagName === 'button' || tagName === 'textarea' || tagName === 'canvas' || e.target.closest('button')) return;
        const isDragHandle = e.target.closest('[data-drag-handle]');
        if (!isDragHandle && !isModularModeRef.current) return;

        const elPos = elementPositions[id];
        if (!elPos) return;
        dragOffsetRef.current = { x: e.clientX - elPos.x, y: e.clientY - elPos.y };
        setActiveDragElement(id);
        activeDragElementRef.current = id;
        isDraggingRef.current = true;
        window.addEventListener('mousemove', handleMouseDrag);
        window.addEventListener('mouseup', handleMouseUp);
    };

    const handleMouseDrag = (e) => {
        if (!isDraggingRef.current || !activeDragElementRef.current) return;
        const id = activeDragElementRef.current;
        const rawNewX = e.clientX - dragOffsetRef.current.x;
        const rawNewY = e.clientY - dragOffsetRef.current.y;
        setElementPositions(prev => ({ ...prev, [id]: { x: rawNewX, y: rawNewY } }));
    };

    const handleMouseUp = () => {
        isDraggingRef.current = false;
        setActiveDragElement(null);
        activeDragElementRef.current = null;
        window.removeEventListener('mousemove', handleMouseDrag);
        window.removeEventListener('mouseup', handleMouseUp);
    };

    const togglePower = () => {
        if (isConnected) { socket.emit('stop_audio'); setIsConnected(false); setIsMuted(false); }
        else {
            const index = micDevices.findIndex(d => d.deviceId === selectedMicId);
            socket.emit('start_audio', { device_index: index >= 0 ? index : null });
            setIsConnected(true); setIsMuted(false);
        }
    };
    const toggleMute = () => {
        if (!isConnected) return;
        if (isMuted) { socket.emit('resume_audio'); setIsMuted(false); }
        else { socket.emit('pause_audio'); setIsMuted(true); }
    };
    const handleSend = (e) => {
        if (e.key === 'Enter' && inputValue.trim()) {
            socket.emit('user_input', { text: inputValue });
            addMessage('You', inputValue); setInputValue('');
        }
    };
    const audioAmp = aiAudioData.reduce((a, b) => a + b, 0) / aiAudioData.length / 255;

    const micLabel = !isConnected ? 'Off' : isMuted ? 'Muted' : 'Listening';

    return (
        <div className="app">
            {isLockScreenVisible && (
                <AuthLock socket={socket} onAuthenticated={() => setIsAuthenticated(true)} onAnimationComplete={() => setIsLockScreenVisible(false)} />
            )}

            {pendingToolConfirmation && (
                <ConfirmationPopup
                    request={pendingToolConfirmation}
                    onConfirm={() => resolveToolConfirmation(true)}
                    onDeny={() => resolveToolConfirmation(false)}
                />
            )}

            {isVideoOn && isHandTrackingEnabled && (
                <div className={`hand-cursor${isPinching ? ' is-pinching' : ''}`} style={{ left: cursorPos.x, top: cursorPos.y }} />
            )}

            <header className="titlebar" style={{ WebkitAppRegion: 'drag' }}>
                <div className="titlebar-brand">
                    <h1 className="titlebar-name">Scarlett</h1>
                    <span className="titlebar-version">v2.0.0</span>
                </div>
                <div className="titlebar-tools" style={{ WebkitAppRegion: 'no-drag' }}>
                    <TopAudioBar audioData={micAudioData} />
                    <time className="clock">{currentTime.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</time>
                    <button className="winbtn" onClick={handleMinimize} aria-label="Minimize"><Minus size={16} /></button>
                    <button className="winbtn" onClick={handleMaximize} aria-label="Maximize"><Square size={12} /></button>
                    <button className="winbtn winbtn-close" onClick={handleCloseRequest} aria-label="Close"><X size={16} /></button>
                </div>
            </header>

            <TimerHUD socket={socket} />

            <div className="body">
                <ToolsModule
                    isConnected={isConnected} isMuted={isMuted} isVideoOn={isVideoOn}
                    isHandTrackingEnabled={isHandTrackingEnabled} showSettings={showSettings}
                    onTogglePower={togglePower} onToggleMute={toggleMute} onToggleVideo={toggleVideo}
                    onToggleSettings={() => setShowSettings(!showSettings)} onToggleHand={() => setIsHandTrackingEnabled(!isHandTrackingEnabled)}
                    toolbarPlugins={toolbarPluginMeta}
                    allPlugins={PLUGIN_META}
                    toolbarPluginIds={toolbarPluginIds}
                    setToolbarPluginIds={setToolbarPluginIds}
                    openPluginIds={Object.keys(activeWindows)}
                    onTogglePlugin={togglePlugin}
                />

                <main className="workspace">
                    <section className="stage">
                        <div className="stage-top">
                            <div className="logo-slot">
                                <Visualizer audioData={aiAudioData} isListening={isConnected && !isMuted} intensity={audioAmp} width={elementSizes.visualizer.w} height={elementSizes.visualizer.h} />
                            </div>

                            <dl className="readout">
                                <dt>Project</dt>
                                <dd>{currentProject}</dd>
                                <dt>Backend</dt>
                                <dd><span className={`status-dot${socketConnected ? ' is-on' : ''}`} />{status}</dd>
                                <dt>Microphone</dt>
                                <dd>{micLabel}</dd>
                                <dt>Camera</dt>
                                <dd>{isVideoOn ? `${fps} fps` : 'Off'}</dd>
                            </dl>

                            <div id="video" className={`camera${isVideoOn ? ' is-on' : ''}`}>
                                <div className="camera-frame">
                                    <video ref={videoRef} autoPlay muted className="camera-source" />
                                    <canvas ref={canvasRef} className="camera-canvas" style={{ transform: isCameraFlipped ? 'scaleX(-1)' : 'none' }} />
                                </div>
                            </div>
                        </div>

                        <div id="cmd" className="terminal-dock">
                            <CmdWindow socket={socket} onClose={() => {}} />
                        </div>
                    </section>

                    <ChatModule
                        messages={messages} inputValue={inputValue} setInputValue={setInputValue} handleSend={handleSend}
                    />
                </main>

                {showSettings && (
                    <SettingsWindow
                        socket={socket} micDevices={micDevices} speakerDevices={speakerDevices} webcamDevices={webcamDevices}
                        selectedMicId={selectedMicId} setSelectedMicId={setSelectedMicId}
                        selectedSpeakerId={selectedSpeakerId} setSelectedSpeakerId={setSelectedSpeakerId}
                        selectedWebcamId={selectedWebcamId} setSelectedWebcamId={setSelectedWebcamId}
                        cursorSensitivity={cursorSensitivity} setCursorSensitivity={setCursorSensitivity}
                        isCameraFlipped={isCameraFlipped} setIsCameraFlipped={setIsCameraFlipped}
                        handleFileUpload={handleFileUpload}
                        toolbarPluginIds={toolbarPluginIds} setToolbarPluginIds={setToolbarPluginIds}
                        onClose={() => setShowSettings(false)}
                    />
                )}

                {Object.keys(activeWindows).map(pluginName => {
                    const PluginComponent = UI_PLUGINS[pluginName];
                    if (!PluginComponent) return null;
                    return (
                        <PluginComponent
                            key={pluginName}
                            socket={socket}
                            position={elementPositions[pluginName]}
                            onClose={() => closeWindow(pluginName)}
                            onMouseDown={(e) => handleMouseDown(e, pluginName)}
                            activeDragElement={activeDragElement}
                            setActiveDragElement={setActiveDragElement}
                            zIndex={getZIndex(pluginName)}
                            data={activeWindows[pluginName]}
                        />
                    );
                })}
            </div>
        </div>
    );
}

export default App;
