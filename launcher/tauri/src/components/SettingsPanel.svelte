<script lang="ts">
  import { LOG_LEVELS } from '../js/menu.js';
  import { uiState } from '../js/state.js';
  import type { Build, Context, SettingsTab } from '../js/types';

  let { ctx, openBuild, opened = $bindable(false) }: { ctx: Context; opened: boolean; openBuild: () => void } = $props();
  let panel: HTMLElement;
  let tab = $state<SettingsTab>('paths');
  let driver = $state('');
  let logLevel = $state('');
  let ps4Textures = $state(false);
  let ps4Cutscenes = $state(false);
  let builds = $state.raw<Build[]>([]);
  const tabs: SettingsTab[] = ['paths', 'system', 'advanced', 'builds'];
  const folders = ['gameDir', 'userDataRoot', 'userDataRootUpdate', 'userDataRootDevelopment', 'userDataRootUpdateDevelopment', 'ps4Dir'];
  const fields = [...folders, 'vulkanDevice', 'extraArgs'];
  const field = (id: string) => panel.querySelector<HTMLInputElement>('#' + id)!;

  // One native executable can serve both releases, with and without Extras.
  function listBuilds(found: Build[]) {
    const files = new Map<string, string[]>();
    function add(path: string, label: string) {
      const labels = files.get(path) ?? [];
      labels.push(label);
      files.set(path, labels);
    }
    for (const b of found) {
      if (b.executable !== b.shadowExecutable) add(b.executable, b.label);
      if (b.shadowExecutable) add(b.shadowExecutable, b.label + ' (Shadow)');
    }
    return Array.from(files, ([path, labels]) => labels.join(' / ') + ': ' + path).join('\n');
  }

  function populate() {
    const basic = ctx.rules.curBuild()?.basic;
    for (const key of fields) {
      const input = field(key);
      const value = ctx.settings[key] ?? '';
      input.value = key === 'vulkanDevice' && Number(value) < 0 ? '' : String(value);
      if (key.startsWith('userDataRoot') || key === 'gameDir') {
        const fallback = ctx.caps.defaults[key] ?? '';
        input.placeholder = basic && key.startsWith('userDataRoot')
          ? fallback.replace(/-normal-016$/, '-basic-016') : fallback;
      }
    }
    driver = ctx.settings.videoDriver ?? '';
    logLevel = ctx.settings.logLevel ?? '';
    ps4Textures = Boolean(ctx.settings.ps4Textures);
    ps4Cutscenes = Boolean(ctx.settings.ps4Cutscenes);
  }

  export function showBuilds(found: Build[]) {
    builds = ctx.caps.builds = found;
    ctx.render();
  }

  export function hide() { opened = false; }

  export function openTab(name: SettingsTab = 'paths') {
    if (!opened) populate();
    tab = name;
    opened = true;
    queueMicrotask(() => { if (panel) panel.scrollTop = 0; });
  }

  export function toggle() {
    if (opened) return hide();
    openTab('paths');
  }

  async function browseFolder(id: string, title: string) {
    const input = field(id);
    const initial = input.value.trim() || input.placeholder || '';
    try {
      const picked = await ctx.host.invoke('pick_folder', { title, initial });
      if (picked) input.value = picked;
    } catch (error) { ctx.showStatus(ctx.describe(error)); }
  }

  async function openFolder(id: string) {
    const input = field(id);
    const path = input.value.trim() || input.placeholder || '';
    if (!path) return;
    try {
      await ctx.host.invoke('open_folder', { path });
    } catch (error) { ctx.showStatus(ctx.describe(error)); }
  }

  async function save() {
    const settings = {
      ...ctx.settings,
      videoDriver: driver,
      logLevel,
      ps4Textures,
      ps4Cutscenes,
      uiState: uiState(ctx.state, ctx.rules),
    };
    for (const key of fields) {
      const value = field(key).value.trim();
      if (key === 'vulkanDevice') {
        if (value === '') {
          settings[key] = -1;
        } else {
          const n = Number(value);
          if (!Number.isInteger(n) || n < 0 || n > 32) {
            tab = 'system';
            queueMicrotask(() => field(key).focus());
            return;
          }
          settings[key] = n;
        }
      } else {
        settings[key] = value;
      }
    }
    try {
      const found = await ctx.host.invoke('save_settings', { settings });
      Object.assign(ctx.settings, settings);
      if (Array.isArray(found)) showBuilds(found);
      hide();
      ctx.render();
      ctx.showStatus(ctx.t('status.saved'));
    } catch (error) { ctx.showStatus(ctx.describe(error)); }
  }
  const t = $derived(ctx.t);
  const levelLabel = (level: string) => level === '' ? t('value.default')
    : level === 'off' ? t('value.off')
    : level[0].toUpperCase() + level.slice(1);
</script>

<div id="setup" class="panel" bind:this={panel} hidden={!opened} aria-label={t('settings.title')}>
  <h2>{t('settings.title')}</h2>
  <div class="tabs" role="tablist" aria-label={t('settings.title')}>
    {#each tabs as id}
      <button type="button" role="tab" id={'tab-' + id} data-tab={id}
        aria-selected={tab === id} aria-controls={'pane-' + id}
        onclick={() => tab = id}>
        {t(`settings.tab.${id}`)}
      </button>
    {/each}
  </div>

  <div id="pane-paths" class="tab-pane" role="tabpanel" aria-labelledby="tab-paths" hidden={tab !== 'paths'}>
    <label><span>{t('settings.gameDir')}</span><span class="pick">
      <input id="gameDir" type="text" spellcheck="false">
      <button type="button" data-browse="gameDir" onclick={() => browseFolder('gameDir', t('settings.gameDir'))}
        aria-label={t('settings.browseFolder', { label: t('settings.gameDir') })}>…</button>
      <button type="button" data-open="gameDir" onclick={() => openFolder('gameDir')}
        aria-label={t('settings.openFolder', { label: t('settings.gameDir') })}>↗</button>
    </span></label>
    <label><span>{t('settings.saveDir')}</span><span class="pick">
      <input id="userDataRoot" type="text" spellcheck="false">
      <button type="button" data-browse="userDataRoot" onclick={() => browseFolder('userDataRoot', t('settings.saveDir'))}
        aria-label={t('settings.browseFolder', { label: t('settings.saveDir') })}>…</button>
      <button type="button" data-open="userDataRoot" onclick={() => openFolder('userDataRoot')}
        aria-label={t('settings.openFolder', { label: t('settings.saveDir') })}>↗</button>
    </span></label>
    <label><span>{t('settings.updateSaveDir')}</span><span class="pick">
      <input id="userDataRootUpdate" type="text" spellcheck="false">
      <button type="button" data-browse="userDataRootUpdate" onclick={() => browseFolder('userDataRootUpdate', t('settings.updateSaveDir'))}
        aria-label={t('settings.browseFolder', { label: t('settings.updateSaveDir') })}>…</button>
      <button type="button" data-open="userDataRootUpdate" onclick={() => openFolder('userDataRootUpdate')}
        aria-label={t('settings.openFolder', { label: t('settings.updateSaveDir') })}>↗</button>
    </span></label>
    <fieldset id="developmentBox" hidden={!(ctx.caps.standalone && (ctx.caps.canBuildDevelopment || builds.some(b => b.development)))}><legend>{t('settings.development')}</legend>
      <p>{t('settings.development.note')}</p>
      <label><span>{t('settings.saveDir.development')}</span><span class="pick">
        <input id="userDataRootDevelopment" type="text" spellcheck="false">
        <button type="button" data-browse="userDataRootDevelopment" onclick={() => browseFolder('userDataRootDevelopment', t('settings.saveDir.development'))}
          aria-label={t('settings.browseFolder', { label: t('settings.saveDir.development') })}>…</button>
        <button type="button" data-open="userDataRootDevelopment" onclick={() => openFolder('userDataRootDevelopment')}
          aria-label={t('settings.openFolder', { label: t('settings.saveDir.development') })}>↗</button>
      </span></label>
      <label><span>{t('settings.updateSaveDir.development')}</span><span class="pick">
        <input id="userDataRootUpdateDevelopment" type="text" spellcheck="false">
        <button type="button" data-browse="userDataRootUpdateDevelopment" onclick={() => browseFolder('userDataRootUpdateDevelopment', t('settings.updateSaveDir.development'))}
          aria-label={t('settings.browseFolder', { label: t('settings.updateSaveDir.development') })}>…</button>
        <button type="button" data-open="userDataRootUpdateDevelopment" onclick={() => openFolder('userDataRootUpdateDevelopment')}
          aria-label={t('settings.openFolder', { label: t('settings.updateSaveDir.development') })}>↗</button>
      </span></label>
    </fieldset>
    <fieldset id="ps4AssetsBox"><legend>{t('settings.ps4')}</legend>
      <p>{t('settings.ps4.note')}</p>
      <label><span>{t('settings.ps4.dir')}</span><span class="pick">
        <input id="ps4Dir" type="text" spellcheck="false">
        <button type="button" data-browse="ps4Dir" onclick={() => browseFolder('ps4Dir', t('settings.ps4.dir'))}
          aria-label={t('settings.browseFolder', { label: t('settings.ps4.dir') })}>…</button>
        <button type="button" data-open="ps4Dir" onclick={() => openFolder('ps4Dir')}
          aria-label={t('settings.openFolder', { label: t('settings.ps4.dir') })}>↗</button>
      </span></label>
      <label class="check"><input id="ps4Textures" type="checkbox" bind:checked={ps4Textures}> {t('settings.ps4.textures')}</label>
      <label class="check"><input id="ps4Cutscenes" type="checkbox" bind:checked={ps4Cutscenes}> {t('settings.ps4.cutscenes')}</label>
    </fieldset>
    <p>{t('settings.help')}</p>
  </div>

  <div id="pane-system" class="tab-pane" role="tabpanel" aria-labelledby="tab-system" hidden={tab !== 'system'}>
    <label id="deviceLabel" hidden={!ctx.caps.backends?.includes('vulkan')}><span>{t('settings.vulkanDevice')}</span><input id="vulkanDevice" type="number" min="0" max="32"></label>
    <div id="videoLabel" hidden={ctx.caps.platform !== 'linux'} class="field">
      <span>{t('settings.displayServer')}</span>
      <input id="videoDriver" type="hidden" value={driver}>
      <span class="seg" role="radiogroup" aria-label={t('settings.displayServer')}>
        {#each ['', 'wayland', 'x11'] as option}
          <button type="button" role="radio" aria-checked={driver === option}
            class={{ on: driver === option }} onclick={() => driver = option} data-video={option}>
            {option === 'wayland' ? 'Wayland' : option === 'x11' ? 'X11' : t('value.auto')}
          </button>
        {/each}
      </span>
    </div>
  </div>

  <div id="pane-advanced" class="tab-pane" role="tabpanel" aria-labelledby="tab-advanced" hidden={tab !== 'advanced'}>
    <div id="logLevelLabel" class="field">
      <span>{t('settings.logLevel')}</span>
      <input id="logLevel" type="hidden" value={logLevel}>
      <span class="seg" role="radiogroup" aria-label={t('settings.logLevel')}>
        {#each LOG_LEVELS as option}
          <button type="button" role="radio" aria-checked={logLevel === option}
            class={{ on: logLevel === option }} onclick={() => logLevel = option} data-log-level={option}>
            {levelLabel(option)}
          </button>
        {/each}
      </span>
    </div>
    <label>
      <span>{t('settings.extraArgs')}</span>
      <input id="extraArgs" type="text" spellcheck="false">
    </label>
    <p class="help-note">{t('settings.extraArgs.help')}</p>
  </div>

  <div id="pane-builds" class="tab-pane" role="tabpanel" aria-labelledby="tab-builds" hidden={tab !== 'builds'}>
    <div class="field"><span>{t('settings.buildsFound')}</span><pre id="buildList">{builds.length ? listBuilds(builds) : ctx.t('settings.buildsFound.none')}</pre></div>
    <p id="launcherVersion">{ctx.caps.version ? ctx.t('settings.version', { version: ctx.caps.version.label + ' · ReXGlue 0.16.0' }) : ''}</p>
  </div>

  <div class="acts">
    <button id="openBuild" type="button" hidden={!ctx.caps.canBuild} onclick={openBuild}>{t('settings.openBuild')}</button>
    <button id="cancelSetup" onclick={hide} type="button">{t('common.cancel')}</button>
    <button id="saveSetup" onclick={save} type="button">{t('common.save')}</button>
  </div>
</div>
