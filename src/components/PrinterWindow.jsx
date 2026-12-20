import React, { useState, useEffect } from 'react';
import { X, RefreshCw, Printer, Thermometer, Clock, FileText, ExternalLink } from 'lucide-react';

const { shell } = window.require('electron');

const PrinterWindow = ({
    socket,
    position,
    onClose,
    activeDragElement,
    onMouseDown,
    zIndex = 40,
    data = {}
}) => {
    const [isDiscovering, setIsDiscovering] = useState(false);
    const [printers, setPrinters] = useState([]);
    const [slicingProgress, setSlicingProgress] = useState({ percent: 0, message: '', active: false });

    useEffect(() => {
        if (socket) {
            handleDiscover();

            const handlePrinterList = (list) => {
                setPrinters(list);
                setIsDiscovering(false);
            };

            const handleStatusUpdate = (updateData) => {
                setPrinters(prev => prev.map(p =>
                    p.name === updateData.printer ? { ...p, status: updateData } : p
                ));
            };

            const handleSlicingProgress = (updateData) => {
                setSlicingProgress({
                    percent: updateData.percent,
                    message: updateData.message,
                    active: updateData.percent < 100
                });
            };

            const handlePrintResult = (result) => {
                if (result.success) {
                    setSlicingProgress({ percent: 100, message: 'Done', active: false });
                } else {
                    setSlicingProgress({ percent: 0, message: 'Failed', active: false });
                }
            };

            socket.on('printer_list', handlePrinterList);
            socket.on('print_status_update', handleStatusUpdate);
            socket.on('slicing_progress', handleSlicingProgress);
            socket.on('print_result', handlePrintResult);

            return () => {
                socket.off('printer_list', handlePrinterList);
                socket.off('print_status_update', handleStatusUpdate);
                socket.off('slicing_progress', handleSlicingProgress);
                socket.off('print_result', handlePrintResult);
            };
        }
    }, [socket]);

    const handleDiscover = () => {
        if (!socket) return;
        setIsDiscovering(true);
        socket.emit('discover_printers');
        setTimeout(() => setIsDiscovering(false), 5000);
    };

    const getStatusClass = (state) => {
        if (!state) return 'is-idle';
        const s = state.toLowerCase();
        if (s.includes('print')) return 'is-printing';
        if (s.includes('paus')) return 'is-paused';
        if (s.includes('error') || s.includes('fail')) return 'is-error';
        return 'is-ready';
    };

    return (
        <div
            id="printer"
            className={`win${activeDragElement === "printer" ? " is-dragging" : ""}`}
            style={{
                left: position?.x || window.innerWidth / 2,
                top: position?.y || window.innerHeight / 2,
                transform: "translate(-50%, -50%)",
                width: 380,
                pointerEvents: 'auto',
                zIndex: zIndex
            }}
        >
            <div
                data-drag-handle
                onMouseDown={(e) => onMouseDown && onMouseDown(e, 'printer')}
                className="win-head"
            >
                <span className="win-title">
                    <Printer size={14} />
                    3D printers
                </span>
                <div className="win-actions">
                    <button
                        onClick={handleDiscover}
                        disabled={isDiscovering}
                        className={`icon-btn${isDiscovering ? ' is-spinning' : ''}`}
                        title="Scan again"
                        aria-label="Scan again"
                    >
                        <RefreshCw size={14} />
                    </button>
                    <button onClick={onClose} className="icon-btn" aria-label="Close">
                        <X size={16} />
                    </button>
                </div>
            </div>

            <div className="win-body win-scroll">
                <div className="printer-add">
                    <div className="set-label">Add a printer by address</div>
                    <input
                        id="printer-name-input"
                        type="text"
                        placeholder="Name, for example Creality K1"
                        className="field"
                    />
                    <div className="printer-add-row">
                        <input
                            id="printer-ip-input"
                            type="text"
                            placeholder="IP address, for example 192.168.1.50"
                            className="field"
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                    const ip = e.target.value.trim();
                                    const nameInput = document.getElementById('printer-name-input');
                                    const name = nameInput?.value.trim() || ip;
                                    if (ip && socket) {
                                        socket.emit('add_printer', { host: ip, name: name, type: 'moonraker' });
                                        e.target.value = '';
                                        if (nameInput) nameInput.value = '';
                                        setIsDiscovering(true);
                                    }
                                }
                            }}
                        />
                        <button
                            className="btn"
                            onClick={() => {
                                const ipInput = document.getElementById('printer-ip-input');
                                const nameInput = document.getElementById('printer-name-input');
                                const ip = ipInput?.value.trim();
                                const name = nameInput?.value.trim() || ip;
                                if (ip && socket) {
                                    socket.emit('add_printer', { host: ip, name: name, type: 'moonraker' });
                                    if (ipInput) ipInput.value = '';
                                    if (nameInput) nameInput.value = '';
                                    setIsDiscovering(true);
                                }
                            }}
                        >
                            Add
                        </button>
                    </div>
                </div>

                {printers.length === 0 ? (
                    <div className="empty">
                        {isDiscovering ? (
                            <>
                                <div className="spinner" />
                                <p>Scanning the network…</p>
                            </>
                        ) : (
                            <p>No printers found. Try adding one by its IP address.</p>
                        )}
                    </div>
                ) : (
                    <div className="printer-list">
                        {slicingProgress.active && (
                            <div className="printer-prep">
                                <div className="printer-prep-head">
                                    <span>Preparing the print</span>
                                    <span>{slicingProgress.percent}%</span>
                                </div>
                                <div className="progress">
                                    <div className="progress-fill" style={{ width: `${slicingProgress.percent}%` }} />
                                </div>
                                <div className="printer-prep-message">{slicingProgress.message}</div>
                            </div>
                        )}

                        {printers.map((printer, idx) => (
                            <div key={idx} className="device">
                                <div className="device-top">
                                    <div className="device-id">
                                        <span className="device-name">{printer.name}</span>
                                        <span className="device-meta">{printer.host}:{printer.port} · {printer.printer_type}</span>
                                    </div>
                                    <div className="printer-badges">
                                        <button
                                            onClick={() => shell.openExternal(`http://${printer.host}`)}
                                            className="chip"
                                            title="Open printer web interface"
                                        >
                                            <ExternalLink size={11} />
                                            Open
                                        </button>
                                        {printer.status && (
                                            <span className={`state ${getStatusClass(printer.status.state)}`}>
                                                {printer.status.state || "idle"}
                                            </span>
                                        )}
                                    </div>
                                </div>

                                {printer.camera_url && (
                                    <div className="printer-camera">
                                        <img
                                            src={printer.camera_url}
                                            alt="Printer camera"
                                            onError={(e) => {
                                                e.target.style.display = 'none';
                                                e.target.nextSibling.style.display = 'flex';
                                            }}
                                        />
                                        <div className="printer-camera-off">
                                            Camera stream unavailable
                                        </div>
                                    </div>
                                )}

                                {printer.status && (
                                    <div className="printer-status">
                                        {printer.status.progress_percent > 0 && (
                                            <div className="progress">
                                                <div
                                                    className="progress-fill"
                                                    style={{ width: `${printer.status.progress_percent}%` }}
                                                />
                                            </div>
                                        )}

                                        <div className="printer-stats">
                                            {printer.status.filename && (
                                                <div className="printer-stat printer-stat-wide">
                                                    <FileText size={12} />
                                                    <span>{printer.status.filename}</span>
                                                </div>
                                            )}
                                            {printer.status.temperatures?.hotend && (
                                                <div className="printer-stat">
                                                    <Thermometer size={12} />
                                                    <span>Nozzle {Math.round(printer.status.temperatures.hotend.current)}°C</span>
                                                </div>
                                            )}
                                            {printer.status.temperatures?.bed && (
                                                <div className="printer-stat">
                                                    <Thermometer size={12} />
                                                    <span>Bed {Math.round(printer.status.temperatures.bed.current)}°C</span>
                                                </div>
                                            )}
                                            {printer.status.time_remaining && (
                                                <div className="printer-stat">
                                                    <Clock size={12} />
                                                    <span>{printer.status.time_remaining} left</span>
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                )}
                            </div>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
};

PrinterWindow.pluginMeta = {
    label: "3D Printers",
    icon: Printer,
};

export default PrinterWindow;
