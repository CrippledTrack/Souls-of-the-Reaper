<script lang="ts">
  import { onMount } from 'svelte';
  import SettingsPanel from './components/SettingsPanel.svelte';
  import BuildPanel from './components/BuildPanel.svelte';
  import Prompt from './components/Prompt.svelte';
  import LanguageMenu from './components/LanguageMenu.svelte';
  import MenuRow from './components/MenuRow.svelte';
  import Profiles from './components/Profiles.svelte';
  import Remap from './components/Remap.svelte';
  import credit from './assets/font-credit.png';
  import { createHost } from './js/host.js';
  import { createI18n, describe } from './js/i18n.js';
  import { LANGS } from './js/languages.js';
  import { buildLaunchConfig } from './js/launch-config.js';
  import { menuHints } from './js/menu-hints';
  import { createMainView } from './js/menu.js';
  import AspectDialog from './components/AspectDialog.svelte';
  import { createProfiles } from './js/profiles.js';
  import { createRules, createState, migrateFps, uiState } from './js/state.js';
  import type { Context, HostText, Settings, Caps } from './js/types';

  const caps: Caps = Object.assign({ platform: 'windows', builds: [], defaults: {}, canBuild: false }, window.LAUNCHER_CAPS);
  const settings: Settings = window.LAUNCHER_SETTINGS ?? {
    gameDir: '', gameDirUpdate: '', userDataRoot: '', userDataRootUpdate: '', vulkanDevice: -1,
  };
  const saved = window.SAVED_STATE;
  const choices = createState(saved, LANGS.length);
  const rules = createRules(caps, choices);
  migrateFps(choices, rules, saved);
  choices.profile = settings.profile ?? '';
  let language = $state(choices.lang);
  const locale = () => LANGS[language]?.ui ?? 'en';
  const t = createI18n(locale);
  const host = createHost(window);
  let status = $state('');
  let launching = $state(false);
  let flash = $state(false);
  let active = $state('path');
  let menu: HTMLElement;

  // Host payloads stay plain JS objects. Refresh the displayed choices after
  // synchronous edits or asynchronous build/profile changes.
  const ctx: Context = {
    caps, settings, state: choices, rules, t, host,
    describe: value => describe(t, value),
    showStatus(text) { status = text; },
    render() {
      language = choices.lang;
      document.documentElement.lang = locale();
      view = snapshot();
      if (view.rows.length && !view.rows.some(row => row.key === active)) active = view.rows[0].key;
    },
  };
  let aspectDialog: AspectDialog;
  let savePrompt: Prompt;
  let profilePrompt: Prompt;
  let panel: SettingsPanel;
  let build: BuildPanel;
  const main = createMainView(ctx, () => aspectDialog.open(), tab => panel.openTab(tab));
  let busy = $state(false);
  let setupOpen = $state(false);
  let buildOpen = $state(false);
  let savePromptOpen = $state(false);
  let profilePromptOpen = $state(false);
  const promptOpen = $derived(savePromptOpen || profilePromptOpen);
  const panelOpen = $derived(setupOpen || buildOpen || promptOpen);

  function dismissPanel(event: KeyboardEvent) {
    if (event.key !== 'Escape') return;
    if (savePromptOpen) savePrompt.cancel();
    else if (profilePromptOpen) profilePrompt.cancel();
    else if (buildOpen) build.close();
    else if (setupOpen) panel.hide();
    else if (main.hasPage(choices.view)) { choices.view = 'main'; ctx.render(); }
  }

  function snapshot() {
    const isRowView = choices.view === 'main' || main.hasPage(choices.view);
    return {
      name: choices.view,
      pageTitle: main.pageTitle(choices.view),
      canPlay: !!caps.builds.length,
      rows: isRowView ? main.rows(choices.view) : [],
      play: t('menu.play'),
    };
  }
  let view = $state.raw(snapshot());

  $effect(() => {
    if (panelOpen) return;
    const selector = view.name === 'main' ? '.opt-row.active' : '.opt-row';
    menu.querySelector<HTMLElement>(selector)?.focus({ preventScroll: true });
  });

  onMount(() => {
    if (caps.localProfiles)
      ctx.profiles = createProfiles(ctx, async text => (await profilePrompt.ask(text, 'profileKeep')) === true);
    panel.showBuilds(caps.builds);
    if (!caps.builds.length) {
      status = t(caps.canBuild ? 'status.noBuild.canBuild' : 'status.noBuild');
      if (caps.canBuild) build.openBuild();
    }
  });

  async function prepareSaves(id: string | null) {
    const selected = caps.builds.find(b => b.id === id);
    if (!selected?.development) return true;
    const offer = await host.invoke('development_saves', { settings, build: selected.id });
    if (!offer) return true;
    const choice = await savePrompt.ask(t('saves.question', offer), 'saveCopy');
    if (choice === null) return false;
    if (choice === 'normal') {
      const key = selected.update ? 'userDataRootUpdateDevelopment' : 'userDataRootDevelopment';
      settings[key] = offer.from;
      await host.invoke('save_settings', { settings });
      return true;
    }
    const copy = choice === 'copy';
    status = t(copy ? 'status.copyingSaves' : 'status.startingFresh');
    await host.invoke('prepare_saves', { settings, build: selected.id, copy });
    return true;
  }

  function externalLink(event: MouseEvent) {
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
    if (!(link instanceof HTMLAnchorElement) || !link.href.startsWith('https://')) return;
    event.preventDefault();
    host.invoke('open_external', { url: link.href }).catch(err => ctx.showStatus(ctx.describe(err)));
  }

  function cycle(key: string, direction: number) {
    active = key;
    main.cycle(key, direction, choices.view);
  }

  function windowAction(action: string) {
    host.invoke('window_action', { action }).catch(error => ctx.showStatus(ctx.describe(error)));
  }

  async function play() {
    if (launching || panelOpen || !caps.builds.length || !savePrompt) return;
    flash = true;
    window.setTimeout(() => flash = false, 220);
    launching = true;
    try {
      await ctx.profiles?.ready();
      const options = buildLaunchConfig(choices, rules, main.eff);
      settings.uiState = uiState(choices, rules);
      if (ctx.profiles) {
        const profile = String(main.eff('profile') ?? '');
        if (profile !== (settings.profile ?? '')) {
          settings.profile = profile;
          await host.invoke('save_settings', { settings });
        }
      }
      if (!await prepareSaves(options.build)) { status = ''; return; }
      status = t('status.starting');
      const unlisten = await host.listen('launch-status', ({ payload }) => {
        status = ctx.describe(payload as HostText);
      });
      try {
        await host.invoke('launch_game', { settings, options });
      } finally {
        unlisten();
      }
    } catch (error) { status = ctx.describe(error); }
    finally { launching = false; }
  }
</script>

<svelte:document onclick={externalLink} onkeydown={dismissPanel} />
<div class="stage">
  <div id="launchStatus" role="status" aria-live="polite">{status}</div>
  <AspectDialog {ctx} bind:this={aspectDialog} />
  <SettingsPanel {ctx} bind:this={panel} bind:opened={setupOpen} openBuild={() => { panel.hide(); build.openBuild(); }} />
  <BuildPanel {ctx} bind:this={build} bind:opened={buildOpen} bind:busy showBuilds={found => panel.showBuilds(found)} />
  <Prompt id="savePrompt" title={t('saves.title')} bind:this={savePrompt} bind:opened={savePromptOpen}>
    {#snippet children(answer)}
      <button id="saveCancel" onclick={() => answer(null)}>{t('common.cancel')}</button>
      <button id="saveFresh" onclick={() => answer('fresh')}>{t('saves.fresh')}</button>
      <button id="saveNormal" onclick={() => answer('normal')}>{t('saves.useNormal')}</button>
      <button id="saveCopy" onclick={() => answer('copy')}>{t('saves.copy')}</button>
    {/snippet}
  </Prompt>
  <Prompt id="profilePrompt" title={t('profiles.deleteTitle')} bind:this={profilePrompt} bind:opened={profilePromptOpen}>
    {#snippet children(answer)}
      <button id="profileKeep" onclick={() => answer(false)}>{t('common.cancel')}</button>
      <button id="profileDelete" onclick={() => answer(true)}>{t('profiles.delete')}</button>
    {/snippet}
  </Prompt>
  <div class="winctl">
    <button id="buildBtn" hidden={!caps.canBuild} disabled={setupOpen || promptOpen} onclick={() => buildOpen ? build.close() : build.openBuild()} class="wbtn" type="button"
      aria-label={t('build.rebuild.title')} title={t('build.rebuild.title')}>
      <span class="wico wico-gear">↻</span>
    </button>
    <button id="setupBtn" disabled={buildOpen || promptOpen} onclick={() => panel.toggle()} class="wbtn" type="button"
      aria-label={t('settings.title')} title={t('settings.title')}>
      <span class="wico wico-gear">⚙</span>
    </button>
    <button id="winClose" onclick={() => windowAction('close')} class="wbtn" type="button"
      aria-label={t('common.close')} title={t('common.close')}>
      <span class="wico wico-close"></span>
    </button>
  </div>
  <LanguageMenu {ctx} selected={language} disabled={panelOpen} />
  <div class="inner" inert={panelOpen}>
    <div class="head" id="dragHead" role="presentation" onpointerdown={e => { if (e.button === 0) windowAction('dragStart'); }}>
      <p class="eyebrow">Diablo III · Reaper of Souls</p>
      <h1 class="title">Souls<i>·</i>of<i>·</i>the<i>·</i>Reaper</h1>
      <div class="flourish"><span class="gem"></span></div>
    </div>
    <div class="midwrap">
      <div class="plaque" id="menu" bind:this={menu} {@attach menuHints}>
        {#if view.name === 'main' || main.hasPage(view.name)}
          {#if view.name !== 'main'}
            <div class="opt-row back" role="button" tabindex="0"
              onclick={() => { choices.view = 'main'; ctx.render(); }}
              onkeydown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choices.view = 'main'; ctx.render(); } }}>
              <span class="frame-band"></span>
              <span class="opt-label">{t('remap.back')}</span>
            </div>
            <div class="subhead">{view.pageTitle}</div>
          {/if}
          {#each view.rows as row (row.key)}
            <MenuRow label={row.label} rowKey={row.key} value={row.value} tip={row.tip}
              nav={!!row.nav || !!row.action} active={active === row.key} focus={() => active = row.key}
              cycle={row.nav || row.action ? undefined : dir => cycle(row.key, dir)} activate={() => {
                if (row.action) row.action();
                else if (row.nav) { active = row.key; choices.view = row.nav; ctx.render(); }
                else if (row.key === 'shadowAspect' && choices.shadowAspect === 'custom') aspectDialog.open();
                else cycle(row.key, 1);
              }} />
          {/each}
        {:else}
          {#key view}
            {#if view.name === 'profiles' && ctx.profiles}
              <Profiles {ctx} profiles={ctx.profiles} />
            {:else}
              <Remap {ctx} disabled={panelOpen} />
            {/if}
          {/key}
        {/if}
      </div>
    </div>
    <div class="foot">
      <button class="play" id="playBtn" disabled={launching || busy || !view.canPlay} onclick={play} style:color={flash ? '#fff6df' : ''}>{view.play}</button>
      <a class="fontlink"
        href="https://fernandoforeroart.com/old-fenris-diablo-iv-official-font" target="_blank" rel="noopener"
        title={t('credit.font')} aria-label={t('credit.font.visit')}>
        <img src={credit} alt="Old Fenris — Fernando Forero" draggable="false">
      </a>
    </div>
  </div>
</div>
