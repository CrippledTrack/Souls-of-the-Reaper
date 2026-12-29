// @ts-check
// Menu state (restored from the host's SAVED_STATE) and the rules derived from
// it and the host's capabilities.
import { newBinds } from './remap.js';
import { ASPECTS, HEIGHTS, validSize } from './shadow.js';

/** Frame rates for D3D12 ROV, and for RTV and Vulkan. Both start at 30, so
 * an index means the same rate in either list (up to 144). */
export const FPS = [[30, 60, 120, 144], [30, 60, 120, 144, 240]];
/** Version of the saved `fps` index: before 2 the RTV/Vulkan list began at 60. */
export const FPS_VERSION = 2;
/**
 * Defaults = RTV @ 120fps (path:1, fps:2 -> FPS[1][2]=120); they apply only on a
 * fresh install. Otherwise the host injects the last-used menu choices as
 * SAVED_STATE, so the launcher reopens on whatever you last played with.
 * vsyncMode -1 is Auto (on for caps up to 60 FPS); the older on/off `vsync`
 * key, which only Vulkan showed, is not read so D3D12 users keep the automatic rule.
 * @type {import('./types').UiState & {profile: string}}
 */
const DEFAULTS = {
  lang: 0, path: 1, fps: 2, res: 0, display: 0, mouse: 0, glyphs: 2, vkpath: 1,
  vsyncMode: -1, backend: 0, linuxRenderer: 0, build: null, profile: '',
  shadowAspect: '16:9', customWidth: 1280, customHeight: 720,
  shadowResolution: 0, shadowMinHeight: 0,
};
const STRING_KEYS = ['build', 'shadowAspect'];

/**
 * @param {import('./types').SavedState | undefined} saved
 * @param {number} languages how many game languages there are
 * @returns {import('./types').MenuState}
 */
export function createState(saved, languages) {
  /** @type {Record<string, unknown>} */
  const values = { ...DEFAULTS };
  if (saved) {
    Object.keys(DEFAULTS).forEach(key => {
      const value = /** @type {Record<string, unknown>} */ (saved)[key];
      if (typeof value === 'number' || (STRING_KEYS.includes(key) && typeof value === 'string')) values[key] = value;
    });
  }
  const state = /** @type {import('./types').MenuState} */ ({ ...values, view: 'main', binds: newBinds() });
  if (!Number.isInteger(state.lang) || state.lang < 0 || state.lang >= languages) state.lang = 0; // saved language no longer offered
  // Retired renderer choices fall back to SDK defaults.
  if (state.path !== 0) state.path = 1;
  if (state.vkpath !== 0) state.vkpath = 1;
  if (state.backend !== 1) state.backend = 0;
  if (!['auto', 'custom', ...Object.keys(ASPECTS)].includes(state.shadowAspect))
    state.shadowAspect = DEFAULTS.shadowAspect;
  if (!validSize(state.customWidth, state.customHeight)) {
    state.customWidth = DEFAULTS.customWidth;
    state.customHeight = DEFAULTS.customHeight;
    if (state.shadowAspect === 'custom') state.shadowAspect = DEFAULTS.shadowAspect;
  }
  if (![0, ...HEIGHTS].includes(state.shadowResolution)) state.shadowResolution = 0;
  return state;
}

/**
 * A frame rate saved before 30 FPS joined the RTV/Vulkan list points one
 * entry too low there: move it up so the same rate stays chosen.
 * @param {import('./types').MenuState} state
 * @param {import('./types').Rules} rules
 * @param {import('./types').SavedState | undefined} saved
 */
export function migrateFps(state, rules, saved) {
  if (!saved || typeof saved.fps !== 'number' || saved.fpsVersion === FPS_VERSION) return;
  if (rules.fpsList() === FPS[1]) state.fps = Math.min(state.fps + 1, FPS[1].length - 1);
}

/**
 * Menu state worth restoring next time (not the remap view or bindings).
 * @param {import('./types').MenuState} state
 * @param {import('./types').Rules} rules
 * @returns {import('./types').UiState}
 */
export function uiState(state, rules) {
  const { lang, path, fps, res, display, mouse, glyphs, vkpath, vsyncMode, backend, linuxRenderer } = state;
  const build = rules.curBuild();
  const { shadowAspect, customWidth, customHeight, shadowResolution, shadowMinHeight } = state;
  return { lang, path, fps, fpsVersion: FPS_VERSION, res, display, mouse, glyphs, vkpath, vsyncMode,
    backend, linuxRenderer, shadowAspect, customWidth, customHeight, shadowResolution,
    shadowMinHeight, build: build ? build.id : null };
}

/**
 * @param {import('./types').Caps} caps
 * @param {import('./types').MenuState} state
 * @returns {import('./types').Rules}
 */
export function createRules(caps, state) {
  const linux = caps.platform === 'linux';
  const mac = caps.platform === 'macos';
  const curBuild = () => (caps.builds && caps.builds.length ? caps.builds.find(b => b.id === state.build) || caps.builds[0] : null);
  // Windows hosts whose single executable holds both renderers offer a choice.
  const winVk = () => !linux && !mac && Array.isArray(caps.backends) && caps.backends.includes('vulkan');
  // Keep the original saved key so existing Shadow selections survive the upgrade.
  const shadowMode = () => {
    const b = curBuild();
    if (!b?.shadowExecutable) return 0;
    if (state.linuxRenderer === 2) return 2;
    return state.linuxRenderer === 1 || b.executable === b.shadowExecutable ? 1 : 0;
  };
  const vk = () => linux || mac || shadowMode() !== 0 || (winVk() && state.backend === 1);
  return {
    linux, mac, winVk, vk, curBuild, shadowMode,
    extras: () => { const b = curBuild(); return !!(b && b.extras); },
    glyphs: () => { const b = curBuild(); return !!(b && b.extras && b.glyphs); },
    fpsList: () => FPS[vk() ? 1 : state.path],
  };
}
