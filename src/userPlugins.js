// Built-in windows plus the ones installed by the user (src/user_plugins/,
// ignored by git). A user window with the same id replaces the built-in one.
import { UI_PLUGINS as BUILTIN, PLUGIN_META as BUILTIN_META } from './pluginRegistry';

const modules = import.meta.glob('./user_plugins/*.jsx', { eager: true });

export const UI_PLUGINS = { ...BUILTIN };
for (const [path, module] of Object.entries(modules)) {
    const id = path.split('/').pop().split('__')[0];
    if (module.default) UI_PLUGINS[id] = module.default;
}

export const PLUGIN_META = [
    ...BUILTIN_META.filter(p => UI_PLUGINS[p.id] === BUILTIN[p.id]),
    ...Object.keys(UI_PLUGINS)
        .filter(id => UI_PLUGINS[id] !== BUILTIN[id])
        .map(id => ({ id, ...(UI_PLUGINS[id].pluginMeta || {}) })),
];
