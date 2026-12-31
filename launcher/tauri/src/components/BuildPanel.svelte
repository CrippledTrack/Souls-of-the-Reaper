<script lang="ts">
  import { onMount, tick, untrack } from 'svelte';
  import type { Build, BuildRequest, Context, ToolReport } from '../js/types';
  import { uiState } from '../js/state.js';

  let { ctx, showBuilds, busy = $bindable(false), opened = $bindable(false) }: {
    ctx: Context; showBuilds: (builds: Build[]) => void; busy: boolean; opened: boolean;
  } = $props();
  const { t, caps, host, settings, rules, describe, showStatus } = untrack(() => ctx);
  const offersDevelopment = !!caps.standalone && caps.canBuildDevelopment === true;
  const developmentOnly = offersDevelopment && caps.canBuildStable === false;
  let channel = $state(developmentOnly ? 'development' : 'stable');
  let panel: HTMLElement;
  let prompt: HTMLElement;
  let decline: HTMLButtonElement;
  let iso: HTMLInputElement;
  let titleUpdate: HTMLInputElement;
  let cmake: HTMLInputElement;
  let update = $state(!!caps.updateInstalled || !!settings.buildTitleUpdate?.trim());
  let both = $state(true);
  let extras = $state(true);
  let shadow = $state(false);
  let regenerate = $state(false);
  const useShadow = $derived(extras && shadow);
  const titles = $derived(update && both ? ['base', 'update'] : [update ? 'update' : 'base']);
  const summary = $derived(titles.length === 2 ? (extras ? 'build.summary.both' : 'build.summary.bothPlain')
    : update ? (extras ? 'build.summary.update' : 'build.summary.updatePlain')
    : (extras ? 'build.summary.base' : 'build.summary.basePlain'));
  let report = $state.raw<ToolReport | null>();
  let job = $state<'build' | 'install' | null>(null);
  let step = $state('');
  let logBox: HTMLElement;
  let stepBox: HTMLElement;
  $effect(() => {
    if (opened && step && !question) stepBox.scrollIntoView?.({ block: 'nearest' });
  });
  const lines: string[] = [];
  const warnings: string[] = [];
  let output = $state('');
  let question = $state('');
  let answer: ((approved: boolean) => void) | undefined;
  const missing = $derived(report?.winget ? report.tools.filter(tool => !tool.found && tool.winget) : []);

  export function openBuild() {
    iso.value = settings.buildIso ?? '';
    titleUpdate.value = settings.buildTitleUpdate ?? '';
    cmake.value = settings.buildCmake ?? '';
    step = '';
    report = undefined;
    clearLog();
    opened = true;
    tick().then(() => { panel.scrollTop = 0; iso.focus({ preventScroll: true }); });
    checkTools();
  }

  export function close() {
    if (busy) return;
    ++checkId;
    opened = false;
    answer?.(false);
  }

  async function pick(kind: string, field: HTMLInputElement) {
    try {
      const path = await host.invoke('pick_file', { kind });
      if (path) {
        field.value = path;
        if (kind === 'titleUpdate') update = true;
        if (kind === 'cmake') await checkTools();
      }
    } catch (error) { step = describe(error); }
  }

  let checkId = 0;
  async function checkTools() {
    const id = ++checkId;
    let result: ToolReport | null = null;
    try { result = await host.invoke('check_build_tools', { cmake: cmake.value.trim(), channel }) || null; }
    catch (error) { if (id === checkId) step = describe(error); }
    // Closing or reopening the panel invalidates any outstanding preflight.
    if (id !== checkId) return undefined;
    report = result;
    return result;
  }

  function clearLog() {
    lines.length = warnings.length = 0;
    output = '';
  }

  async function install() {
    if (job) return;
    job = 'install';
    busy = true;
    ++checkId;
    clearLog();
    step = t('build.step.installing');
    try {
      report = await host.invoke('install_tools', { cmake: cmake.value.trim(), channel });
      if (report) step = t(report.ready ? 'build.step.installed' : 'build.step.stillMissing');
      else await checkTools();
    } catch (error) { step = describe(error); await checkTools(); }
    finally { job = null; busy = false; }
  }

  function askDownloads(report: ToolReport, converter: boolean) {
    const { sdk, sources } = report;
    const parts: string[] = [];
    if (sources) parts.push(t('build.download.sources', { repository: sources.repository, commit: sources.commit.slice(0, 8) }));
    if (sdk.stale) parts.push(t('build.download.sdkRebuild', { commit: (sdk.commit ?? '').slice(0, 8) }));
    else if (!sdk.installed) {
      const repository = sdk.repository || t('build.download.pinned');
      const source = sdk.commit ? t('build.download.atCommit', { source: repository, commit: sdk.commit.slice(0, 8) }) : repository;
      parts.push(t('build.download.sdk', { source }));
    }
    if (converter) parts.push(t('build.download.converter'));
    question = t(parts.length > 1 ? 'build.download.questionMany' : 'build.download.questionOne',
      { needs: parts.join(t('build.download.and')) });
    tick().then(() => {
      if (!question) return;
      prompt.scrollIntoView?.({ block: 'nearest' });
      decline.focus({ preventScroll: true });
    });
    return new Promise<boolean>(resolve => {
      answer = approved => { answer = undefined; question = ''; resolve(approved); };
    });
  }

  onMount(() => {
    const unlisten = host.listen('build-output', ({ payload }) => {
      const progress = /^::step::(\d+)\/(\d+)::(.*)$/.exec(payload);
      if (progress) {
        step = t('build.step.progress', { step: progress[1], steps: progress[2], name: progress[3] });
        return;
      }
      if (payload === '::done::') return;
      if (payload.startsWith('::warning::')) {
        warnings.push(payload.slice(11));
        payload = t('build.log.warning', { warning: payload.slice(11) });
      }
      lines.push(payload);
      if (lines.length > 400) lines.shift();
      output = lines.join('\n');
      tick().then(() => { if (logBox) logBox.scrollTop = logBox.scrollHeight; });
    });
    return () => { void unlisten.then(stop => stop()); };
  });

  function cancel() {
    step = t('build.step.cancelling');
    host.invoke('cancel_build').catch(error => { step = describe(error); });
  }

  async function start() {
    // Hold the lock during tool checks and the download question too.
    if (job) return;
    job = 'build';
    try { await runBuild(); }
    finally { job = null; busy = false; }
  }

  function pickBuilt(builds: Build[], request: BuildRequest) {
    const development = request.channel === 'development';
    const update = request.variants.some(v => v.startsWith('update'));
    const extras = request.variants.some(v => !v.endsWith('-plain'));
    const score = (b: Build) => (b.update ? 2 : 0) + (b.extras ? 1 : 0);
    return builds
      .filter(b => !!b.development === development && b.update === update && !!b.basic === !extras
        && (request.shadow ? !!b.shadowExecutable : b.executable !== b.shadowExecutable))
      .sort((a, b) => score(b) - score(a))[0];
  }

  async function runBuild() {
    settings.buildIso = iso.value.trim();
    settings.buildTitleUpdate = titleUpdate.value.trim();
    settings.buildCmake = cmake.value.trim();
    settings.uiState = uiState(ctx.state, rules);
    const request: BuildRequest = {
      iso: settings.buildIso, titleUpdate: settings.buildTitleUpdate, cmake: settings.buildCmake,
      ...(useShadow ? { shadow: true } : {}),
      ...(regenerate ? { regenerate: true } : {}),
      variants: titles.map(title => extras ? title : title + '-plain'),
      downloadSdk: false, downloadSources: false, channel,
    };
    clearLog();
    const setStep = (text: string) => { step = text; };
    setStep(t('build.step.checkingTools'));
    // An unavailable check (null) is left to the host, which checks again before it runs anything.
    const report = await checkTools();
    if (report === undefined) return;
    if (titles.length === 2 && report?.lld === false) {
      setStep(t('build.tools.lld'));
      return;
    }
    if (report && !report.ready) {
      setStep(t('build.step.installMissing'));
      return;
    }
    const converter = !!request.shadow && !report?.converter?.installed;
    if (report && (report.sources || !report.sdk.installed || converter)) {
      const agreed = await askDownloads(report, converter);
      if (!opened) return;
      if (!agreed) { setStep(t('build.step.declined')); return; }
      request.downloadSdk = !report.sdk.installed || converter;
      request.downloadSources = Boolean(report.sources);
    }
    setStep(t('build.step.checkingInputs'));
    busy = true;
    try {
      const builds = await host.invoke('start_build', { settings, request });
      // Select what was just built, so Play runs it.
      const pick = pickBuilt(builds, request);
      if (pick) {
        ctx.state.build = pick.id;
        ctx.state.linuxRenderer = request.shadow ? 1 : 0;
      }
      showBuilds(builds);
      // Back to the main screen; failures and cancellations stay in the panel.
      opened = false;
      const built = pick ? pick.label : '';
      showStatus(warnings.length ? t('status.built.warning', { warning: warnings.join(' ') })
        : !pick ? t('status.built')
          : t(request.channel === 'development' ? 'status.built.development' : 'status.built.selected', { build: built }));
    } catch (error) {
      setStep(describe(error));
    }
  }

</script>

<div id="buildPanel" bind:this={panel} class="panel" hidden={!opened} aria-label={t('build.title')}>
  <h2>{t('build.title')}</h2>
  <p id="buildIntro">{t(caps.platform === 'windows' ? 'build.intro.windows'
    : caps.platform === 'macos' ? 'build.intro.macos' : 'build.intro')}</p>
  <label><span>{t('build.iso')}</span><span class="pick">
    <input id="buildIso" bind:this={iso} disabled={!!job} type="text" spellcheck="false">
    <button type="button" data-pick="iso" disabled={!!job} onclick={() => pick('iso', iso)}
      aria-label={t('build.iso.browse')}>…</button>
  </span></label>
  <label><span>{t('build.titleUpdate')}</span><span class="pick">
    <input id="buildTitleUpdate" type="text" spellcheck="false" bind:this={titleUpdate} disabled={!!job}
      onchange={() => { if (titleUpdate.value.trim()) update = true; }}
      placeholder={t('build.titleUpdate.placeholder')}>
    <button type="button" data-pick="titleUpdate" disabled={!!job} onclick={() => pick('titleUpdate', titleUpdate)}
      aria-label={t('build.titleUpdate.browse')}>…</button>
  </span></label>
  <div id="versionRow" class="field" hidden={!offersDevelopment || developmentOnly}>
    <span>{t('build.version')}</span>
    <span class="seg" role="radiogroup" aria-label={t('build.version')}>
      {#each ['stable','development'] as version}
        <button type="button" role="radio" aria-checked={channel === version} data-channel={version}
          disabled={!!job} class={{ on: channel === version }}
          onclick={() => { channel = version; checkTools(); }}>
          {version === 'development' ? t('build.version.development', { commit: caps.version?.label ?? '' })
            : t('build.version.stable', { tag: caps.stable?.tag ?? '' })}
        </button>
      {/each}
    </span>
  </div>
  <fieldset id="buildVariants"><legend>{t('build.what')}</legend>
    <label><input id="optUpdate" type="checkbox" bind:checked={update} disabled={!!job}><span>{t('build.option.update')}</span></label>
    <label id="bothRow" hidden={!update}><input id="optBoth" type="checkbox" bind:checked={both} disabled={!!job}><span>{t('build.option.both')}</span></label>
    <label><input id="optExtras" type="checkbox" bind:checked={extras} disabled={!!job}><span>{t('build.option.extras')}</span></label>
    <label><input id="optShadow" type="checkbox" checked={useShadow} disabled={!extras || !!job}
        onchange={e => shadow = e.currentTarget.checked}><span>{t('build.option.shadow')}</span></label>
    <label><input id="optRegenerate" type="checkbox" bind:checked={regenerate} disabled={!!job}><span>{t('build.option.regenerate')}</span></label>
    <p id="buildSummary">{[t(summary), useShadow ? t('build.summary.shadow') : '', update ? t('build.summary.overlay') : '',
      !caps.standalone ? '' : channel === 'development' ? t('build.summary.development', { commit: caps.version?.label ?? '' })
        : caps.stable ? t('build.summary.stable', { tag: caps.stable.tag }) : ''].filter(Boolean).join(' ')}</p>
  </fieldset>
  <label id="cmakeLabel" hidden={caps.platform === 'windows'}><span>{t('build.cmake')}</span><span class="pick">
    <input id="buildCmake" type="text" spellcheck="false" bind:this={cmake} disabled={!!job} onchange={checkTools}>
    <button type="button" data-pick="cmake" disabled={!!job} onclick={() => pick('cmake', cmake)}
      aria-label={t('build.cmake.browse')}>…</button>
  </span></label>
  {#snippet tool(ok: boolean, text: string, note: string, url?: string)}
    <li class={ok ? 'ok' : 'miss'}>{ok ? '✓' : '✗'} {text}
      {#if !ok && url}<a href={url}> {t('build.tools.getIt')}</a>{/if}
      {#if !ok && note}<small>{note}</small>{/if}
    </li>
  {/snippet}
  <div class="field" id="toolsLabel" hidden={busy}><span>{t('build.tools')}</span>
    <ul id="toolList">
      {#if report}
        {#each report.tools as item}
          {@render tool(item.found, item.label, describe(item.note), item.url)}
        {/each}
        {#each report.warnings ?? [] as warning}<li class="warn">! {describe(warning)}</li>{/each}
        {#if titles.length === 2 && report.lld !== undefined}
          {@render tool(report.lld, 'ld.lld', t('build.tools.lld'))}
        {/if}
        {#if report.sources}
          {@render tool(false, t('build.tools.sources', { commit: report.sources.commit.slice(0, 8) }), t('build.tools.sources.note'))}
        {/if}
        {@render tool(report.sdk.installed, report.sdk.commit ? t('build.tools.sdk.pinned', { commit: report.sdk.commit.slice(0, 8) })
          : t('build.tools.sdk'), t(report.sdk.stale ? 'build.tools.sdk.stale' : 'build.tools.sdk.missing'))}
        {#if useShadow}
          {@render tool(!!report.converter?.installed, 'XenosRecomp', t('build.tools.converter'))}
        {/if}
      {:else if report === null}
        {t('build.tools.unavailable')}
      {/if}
    </ul>
  </div>
  <div id="wingetRow" hidden={job === 'install' || !missing.length}>
    <button id="installTools" disabled={!!job} type="button" onclick={install}>{t('build.winget.install')}</button>
    <small id="wingetNote">{t('build.winget.note', { tools: missing.map(item => item.label).join(', ') })}
      {missing.some(item => item.id === 'msvc') ? t('build.winget.visualStudio') : ''}</small>
  </div>
  <pre id="buildLog" bind:this={logBox}>{output}</pre>
  <div id="sdkPrompt" bind:this={prompt} role="alertdialog" aria-label={t('build.download.title')} hidden={!question}>
    <span id="sdkPromptText">{question}</span>
    <div class="acts">
      <button id="sdkNo" bind:this={decline} onclick={() => answer?.(false)}>{t('build.download.no')}</button>
      <button id="sdkYes" onclick={() => answer?.(true)}>{t('build.download.yes')}</button>
    </div>
  </div>
  <div id="buildStep" bind:this={stepBox} role="status" aria-live="polite">{step}</div>
  <div class="acts">
    <button id="recheckTools" disabled={!!job} onclick={checkTools}>{t('build.checkTools')}</button>
    <button id="closeBuild" disabled={busy} onclick={close}>{t('common.close')}</button>
    <button id="cancelBuild" hidden={!busy || job !== 'build'} onclick={cancel}>{t('build.cancel')}</button>
    <button id="startBuild" hidden={busy} disabled={!!job} onclick={start}>{t(caps.builds?.length ? 'build.rebuild' : 'build.start')}</button>
  </div>
</div>
