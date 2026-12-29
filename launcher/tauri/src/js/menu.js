// @ts-check
// Main menu view. Each row lists its allowed state values; a stored value
// outside that list (e.g. "In-game" after switching to a normal build)
// displays and launches as the row's first choice.
// Language is not one of these rows: it lives in the top-left language button
// (LanguageMenu.svelte). Keyboard and gamepads all compete for player 1 at the title
// screen, so there is no control-mode row; only the mouse-as-camera toggle and
// the key remap stay here.

import { IN_GAME } from './profiles.js';
import { FPS } from './state.js';
import { ASPECTS, HEIGHTS, dynamicFloors } from './shadow.js';

/**
 * @typedef {object} RowDef
 * @property {string} key state key the row changes
 * @property {string} label
 * @property {string} [tip]
 * @property {{v: any, t: string}[]} opts
 * @property {boolean} [novals] shows no value (input or nav rows)
 * @property {'remap' | 'profiles'} [nav] the view the row opens
 */

/** @param {import('./types').Context} ctx @param {() => void} editAspect */
export function createMainView(ctx, editAspect) {
  const { state, caps, rules, t } = ctx;
  /** @param {string[]} labels */
  const opts = labels => labels.map((text, v) => ({ v, t: text }));

  /** @returns {RowDef[]} */
  function mainRows() {
    const ext = rules.extras(), ingame = ext ? [{ v: -1, t: t('value.inGame') }] : [];
    /** @type {RowDef[]} */
    const rows = [];
    if (caps.builds && caps.builds.length)
      rows.push({ key: 'build', label: t('menu.gameVersion'), opts: caps.builds.map(b => ({ v: b.id, t: b.label })), tip: t('menu.gameVersion.tip') });
    const b = rules.curBuild();
    if (b?.shadowExecutable) {
      const modes = opts(['Vulkan', 'Shadow', t('menu.compare')]);
      if (b.executable === b.shadowExecutable) modes.shift();
      else if (rules.winVk()) modes.unshift({ v: -1, t: 'D3D12' });
      rows.push({ key: 'renderer', label: t('menu.renderer'), tip: t('menu.shadow.tip'), opts: modes });
    } else if (rules.winVk()) {
      rows.push({ key: 'backend', label: t('menu.renderer'), opts: opts(['D3D12', 'Vulkan']), tip: t('menu.renderer.tip') });
    }
    if (rules.shadowMode() === 1) {
      rows.push({ key: 'shadowAspect', label: t('menu.aspect'), tip: t('menu.aspect.tip'),
        opts: [...Object.keys(ASPECTS).map(ratio => ({ v: ratio, t: ratio })),
          { v: 'auto', t: t('value.auto') },
          { v: 'custom', t: `${state.customWidth}×${state.customHeight}…` }] });
    } else if (rules.vk())
      rows.push({ key: 'vkpath', label: t('menu.renderPath'), opts: opts(['FSI', 'FBO']), tip: t('menu.renderPath.vulkanTip') });
    else if (!rules.vk())
      rows.push({ key: 'path', label: t('menu.renderPath'), opts: opts(['ROV', 'RTV']), tip: t('menu.renderPath.tip') });
    rows.push({ key: 'fps', label: t('menu.frameRate'), tip: t('menu.frameRate.tip'), opts: opts(rules.fpsList().map(f => f + ' FPS')) });
    rows.push({ key: 'vsyncMode', label: t('menu.vsync'), tip: t('menu.vsync.tip') + (rules.shadowMode() ? ' ' + t('menu.vsync.shadow') : ''),
      opts: [{ v: -1, t: t('value.auto') }, { v: 1, t: t('value.on') }, { v: 0, t: t('value.off') }] });
    if (rules.shadowMode() !== 1)
      rows.push({ key: 'res', label: t('menu.internalResolution'), opts: ingame.concat(opts(['1×', '2×', '3×'])),
        tip: t('menu.internalResolution.tip') + (ext ? ' ' + t('menu.inGame.tip') : '') });
    if (rules.shadowMode()) {
      rows.push({ key: 'shadowResolution', label: t('menu.shadowResolution'), tip: t('menu.shadowResolution.tip'),
        opts: [{ v: 0, t: t('value.native') }, ...HEIGHTS.map(v => ({ v, t: `${v}p` }))] });
      const floors = dynamicFloors(state);
      if (floors.length)
        rows.push({ key: 'shadowMinHeight', label: t('menu.dynamicResolution'), tip: t('menu.dynamicResolution.tip'),
          opts: [{ v: 0, t: t('value.off') }, ...floors.map(v => ({ v, t: t('value.minimum', { height: v }) }))] });
    }
    rows.push({ key: 'display', label: t('menu.display'), opts: ingame.concat(opts([t('value.fullscreen'), t('value.windowed')])),
      tip: ext ? t('menu.inGame.tip') : t('menu.display.tip') });
    rows.push({ key: 'mouse', label: t('menu.mouse'), tip: t('menu.mouse.tip'), opts: opts([t('value.off'), t('value.on')]) });
    // The cvar behind this only exists in extras builds, and not in releases before it.
    if (rules.glyphs()) rows.push({ key: 'glyphs', label: t('menu.buttonIcons'), opts: opts(['Xbox', 'PlayStation', t('value.auto')]), tip: t('menu.buttonIcons.tip') });
    // Player 1's profile, from the chosen build's save folder (hosts that keep profiles).
    if (ctx.profiles) {
      // Choose in game is always offered, last: the game then asks Player 1 at start.
      rows.push({ key: 'profile', label: t('menu.profile'), tip: t('menu.profile.tip'),
        opts: ctx.profiles.list().map(p => ({ v: p.xuid, t: p.name })).concat([{ v: IN_GAME, t: t('menu.profile.inGame') }]) });
      rows.push({ key: 'profiles', label: t('menu.manageProfiles'), nav: 'profiles', novals: true, opts: [] });
    }
    rows.push({ key: 'remap', label: t('menu.remap'), tip: t('menu.remap.tip'), nav: 'remap', novals: true, opts: [] });
    return rows;
  }

  /** @type {Record<string, any>} */
  const values = state;
  /** @param {RowDef} d */
  const effIdx = d => {
    const value = d.key === 'renderer' ? (rules.vk() ? rules.shadowMode() : -1) : values[d.key];
    return Math.max(0, d.opts.findIndex(o => o.v === value));
  };
  /**
   * The value a row launches with: its stored value, or its first choice when the
   * stored one is not offered.
   * @param {string} key
   */
  function eff(key) {
    const d = /** @type {RowDef} */ (mainRows().find(r => r.key === key));
    return d.opts[effIdx(d)].v;
  }
  /**
   * @param {string} key
   * @param {number} dir
   */
  function cycle(key, dir) {
    const d = /** @type {RowDef} */ (mainRows().find(r => r.key === key)), n = d.opts.length;
    const value = d.opts[(effIdx(d) + dir + n) % n].v;
    if (key === 'shadowAspect' && value === 'custom') return editAspect();
    if (key === 'renderer') {
      state.linuxRenderer = Math.max(0, value);
      if (rules.winVk() && value <= 0) state.backend = value === -1 ? 0 : 1;
    } else {
      values[key] = value;
    }
    if (key === 'path' && state.fps >= FPS[state.path].length) state.fps = FPS[state.path].length - 1;
    ctx.render();
  }

  function rows() {
    if (ctx.profiles && caps.builds?.length) ctx.profiles.follow(eff('build'));
    return mainRows().map(d => ({
      ...d, value: d.novals ? undefined : d.opts[effIdx(d)].t,
    }));
  }

  return { rows, cycle, eff };
}
