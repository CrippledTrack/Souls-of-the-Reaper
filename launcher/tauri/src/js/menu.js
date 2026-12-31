// @ts-check
// Main menu view. Each row lists its allowed state values; a stored value
// outside that list (e.g. "In-game" after switching to a normal build)
// displays and launches as the row's first choice.
// Language is not one of these rows: it lives in the top-left language button
// (LanguageMenu.svelte). Keyboard and gamepads all compete for player 1 at the title
// screen, so there is no control-mode row; only the mouse-as-camera toggle and
// the key remap stay here.

import { FPS } from './state.js';
import { ASPECTS, HEIGHTS, dynamicFloors } from './shadow.js';

/**
 * @typedef {object} RowDef
 * @property {string} key state key the row changes
 * @property {string} label
 * @property {string} [tip]
 * @property {{v: any, t: string}[]} opts
 * @property {boolean} [novals] shows no value (input or nav rows)
 * @property {'remap' | 'profiles' | 'advanced'} [nav] the view the row opens
 * @property {() => void} [action] custom action when activated (e.g. open a settings tab)
 * @property {string} [display] fixed display text for an action row
 */

export const LOG_LEVELS = ['', 'off', 'error', 'warn', 'info', 'debug', 'trace'];

/**
 * @param {import('./types').Context} ctx
 * @param {() => void} editAspect
 * @param {(tab: import('./types').SettingsTab) => void} [openSettings]
 */
export function createMainView(ctx, editAspect, openSettings) {
  const { state, settings, caps, rules, t } = ctx;
  /** @param {string[]} labels */
  const opts = labels => labels.map((text, v) => ({ v, t: text }));
  /** @param {string} level */
  const levelLabel = level => level === '' ? t('value.default')
    : level === 'off' ? t('value.off')
    : level[0].toUpperCase() + level.slice(1);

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
      const profiles = ctx.profiles.list().map(p => ({ v: p.xuid, t: p.name }));
      if (!profiles.length) profiles.push({ v: '', t: ctx.settings.username || 'User' });
      profiles.push({ v: 'ingame', t: t('menu.profile.inGame') });
      rows.push({ key: 'profile', label: t('menu.profile'), tip: t('menu.profile.tip'), opts: profiles });
      rows.push({ key: 'profiles', label: t('menu.manageProfiles'), nav: 'profiles', novals: true, opts: [] });
    }
    rows.push({ key: 'remap', label: t('menu.remap'), tip: t('menu.remap.tip'), nav: 'remap', novals: true, opts: [] });
    rows.push({ key: 'advanced', label: t('menu.advanced'), tip: t('menu.advanced.tip'), nav: 'advanced', novals: true, opts: [] });
    return rows;
  }

  /** @returns {RowDef[]} */
  function advancedRows() {
    const rawArgs = (settings.extraArgs ?? '').trim();
    const argsSummary = rawArgs ? (rawArgs.length > 20 ? rawArgs.slice(0, 19) + '…' : rawArgs) : t('value.none');
    return [
      {
        key: 'logLevel',
        label: t('menu.logLevel'),
        tip: t('menu.logLevel.tip'),
        opts: LOG_LEVELS.map(v => ({ v, t: levelLabel(v) })),
      },
      {
        key: 'extraArgs',
        label: t('menu.extraArgs'),
        tip: t('menu.extraArgs.tip'),
        opts: [],
        display: argsSummary,
        action: () => openSettings?.('advanced'),
      },
    ];
  }

  /** @type {Record<string, { title: () => string; rows: () => RowDef[] }>} */
  const pages = {
    advanced: { title: () => t('menu.advanced.header'), rows: advancedRows },
  };

  /** @param {string} view */
  const hasPage = view => Object.prototype.hasOwnProperty.call(pages, view);
  /** @param {string} view */
  const pageTitle = view => (hasPage(view) ? pages[view].title() : '');
  /** @param {string} [view] */
  const rowsFor = (view = 'main') => (view === 'main' ? mainRows() : hasPage(view) ? pages[view].rows() : []);

  /** @type {Record<string, any>} */
  const values = state;
  /** @param {RowDef} d */
  const effIdx = d => {
    const value = d.key === 'renderer'
      ? (rules.vk() ? rules.shadowMode() : -1)
      : d.key === 'logLevel'
        ? (settings.logLevel ?? '')
        : values[d.key];
    return Math.max(0, d.opts.findIndex(o => o.v === value));
  };
  /**
   * The value a row launches with: its stored value, or its first choice when the
   * stored one is not offered.
   * @param {string} key
   */
  function eff(key) {
    const d = /** @type {RowDef} */ (mainRows().find(r => r.key === key) ?? advancedRows().find(r => r.key === key));
    return d.opts[effIdx(d)].v;
  }
  /**
   * @param {string} key
   * @param {number} dir
   * @param {string} [view]
   */
  function cycle(key, dir, view = 'main') {
    const d = rowsFor(view).find(r => r.key === key);
    if (!d || !d.opts.length) return;
    const n = d.opts.length;
    const value = d.opts[(effIdx(d) + dir + n) % n].v;
    if (key === 'shadowAspect' && value === 'custom') return editAspect();
    if (key === 'renderer') {
      state.linuxRenderer = Math.max(0, value);
      if (rules.winVk() && value <= 0) state.backend = value === -1 ? 0 : 1;
    } else if (key === 'logLevel') {
      settings.logLevel = value;
    } else {
      values[key] = value;
    }
    if (key === 'path' && state.fps >= FPS[state.path].length) state.fps = FPS[state.path].length - 1;
    ctx.render();
  }

  /** @param {string} [view] */
  function rows(view = 'main') {
    if (view === 'main' && ctx.profiles && caps.builds?.length) ctx.profiles.follow(eff('build'));
    return rowsFor(view).map(d => ({
      ...d,
      value: d.display !== undefined ? d.display : d.novals ? undefined : d.opts[effIdx(d)].t,
    }));
  }

  return { rows, cycle, eff, hasPage, pageTitle };
}
