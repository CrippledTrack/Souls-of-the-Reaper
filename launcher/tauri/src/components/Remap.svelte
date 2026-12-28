<script lang="ts">
  import { ACTIONS, keyLabel, newBinds } from '../js/remap.js';
  import type { Context, MessageKey } from '../js/types';
  import MenuRow from './MenuRow.svelte';

  let { ctx, disabled }: { ctx: Context; disabled: boolean } = $props();
  let listening = $state('');
  $effect(() => { if (disabled) listening = ''; });
  const { state: choices, t } = $derived(ctx);

  function capture(e: KeyboardEvent) {
    if (!listening || disabled) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key !== 'Escape') choices.binds[listening] = keyLabel(e);
    listening = '';
    ctx.render();
  }
</script>

<svelte:window onkeydowncapture={capture} />
<MenuRow label={t('remap.back')} nav back activate={() => { choices.view = 'main'; ctx.render(); }} />
<div class="subhead">{t('remap.header')}</div>
<div class="hint">{t('menu.remap.tip')}</div>
{#each ACTIONS as action}
  <MenuRow label={t(`remap.action.${action}` as MessageKey)}
    listening={listening === action} value={listening === action ? t('remap.pressKey') : choices.binds[action]}
    activate={() => listening = action} />
{/each}
<div class="hint">{t('remap.cancelHint')}</div>
<MenuRow label={t('remap.reset')} nav activate={() => { choices.binds = newBinds(); ctx.render(); }} />
