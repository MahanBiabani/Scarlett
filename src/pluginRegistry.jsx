import MusicWindow from './components/MusicWindow.jsx';
import CadWindow from './components/CadWindow.jsx';
import KasaWindow from './components/KasaWindow.jsx';
import DoorWindow from './components/DoorWindow.jsx';
import PrinterWindow from './components/PrinterWindow.jsx';
import BrowserWindow from './components/BrowserWindow.jsx';
import ChessWindow from './components/ChessWindow.jsx';
import MemoryWindow from './components/MemoryWindow.jsx';
import CodeViewerWindow from './components/CodeViewerWindow.jsx';

export const UI_PLUGINS = {
    music: MusicWindow,
    cad: CadWindow,
    kasa: KasaWindow,
    door: DoorWindow,
    printer: PrinterWindow,
    browser: BrowserWindow,
    chess: ChessWindow,
    memory: MemoryWindow,
    code_viewer: CodeViewerWindow,
};

export const PLUGIN_META = [
    { id: 'music', ...(MusicWindow.pluginMeta || {}) },
    { id: 'cad', ...(CadWindow.pluginMeta || {}) },
    { id: 'kasa', ...(KasaWindow.pluginMeta || {}) },
    { id: 'door', ...(DoorWindow.pluginMeta || {}) },
    { id: 'printer', ...(PrinterWindow.pluginMeta || {}) },
    { id: 'browser', ...(BrowserWindow.pluginMeta || {}) },
    { id: 'chess', ...(ChessWindow.pluginMeta || {}) },
    { id: 'memory', ...(MemoryWindow.pluginMeta || {}) },
    { id: 'code_viewer', ...(CodeViewerWindow.pluginMeta || {}) },
];
