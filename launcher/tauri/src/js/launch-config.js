// @ts-check
// What Play sends to the host (Rust: game::GameOptions).
import { LANGS } from './languages.js';
import { dynamicFloors, shadowSize } from './shadow.js';
/**
 * @param {import('./types').MenuState} state
 * @param {import('./types').Rules} rules
 * @param {(key: string) => any} eff the value a menu row launches with (menu.js)
 * @returns {import('./types').LaunchConfig}
 */
export function buildLaunchConfig(state, rules, eff) {
  const b = rules.curBuild(), shadow = rules.shadowMode(), display = eff('display');
  const fps = rules.fpsList()[eff('fps')];
  return {
    // Selected build, Vulkan path, and null/0 for "In-game" display/resolution.
    build: b ? b.id : null,
    vkPath: state.vkpath === 0 ? 'fsi' : 'fbo',
    rtp: state.path === 0 ? 'rov' : 'rtv',
    fps,
    backend: rules.vk() ? ['vulkan', 'shadow', 'compare'][shadow] : 'd3d12',
    ...(shadow === 1 ? { shadowSize: shadowSize(state) } : {}),
    ...(shadow ? {
      shadowHeight: state.shadowResolution,
      shadowMinHeight: dynamicFloors(state).includes(state.shadowMinHeight) ? state.shadowMinHeight : 0,
    } : {}),
    vsync: eff('vsyncMode') === -1 ? fps <= 60 : eff('vsyncMode') === 1,
    // Keyboard always races for a slot alongside gamepads - no launcher-side
    // control-mode pin. Only whether the mouse also drives the camera stays a
    // launcher choice.
    mnkMode: true,
    mnkMouse: state.mouse === 1,
    glyphs: rules.glyphs() ? ['xbox', 'playstation', 'auto'][eff('glyphs')] : 'xbox',
    resScale: shadow === 1 ? 0 : eff('res') + 1,
    fullscreen: display === -1 ? null : display === 0,
    lang: state.lang,
    langId: LANGS[state.lang].langId,
    countryId: LANGS[state.lang].countryId,
  };
}
