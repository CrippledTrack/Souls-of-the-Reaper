<script lang="ts">
  import { LANGS } from '../js/languages.js';
  import type { Context } from '../js/types';

  let { ctx, selected, disabled }: { ctx: Context; disabled: boolean; selected: number } = $props();
  let open = $state(false);
  const current = $derived(LANGS[selected]);

  function choose(index: number) {
    ctx.state.lang = index;
    open = false;
    ctx.render();
  }
  const t = $derived(ctx.t);
</script>

<svelte:document onclick={() => open = false} onkeydown={e => { if (e.key === 'Escape') open = false; }} />
<div class="langctl">
  <button id="langBtn" {disabled} class="langbtn" type="button" aria-haspopup="true" aria-expanded={open}
    title={t('menu.language')} aria-label={t('menu.language')}
    onclick={e => { e.stopPropagation(); open = !open; }}>
    <span id="langBtnLabel">{(current.code || current.name.slice(0, 2)).toUpperCase()}</span>
  </button>
  <div id="langPopup" class={['lang-popup', { open }]} role="menu" >
    {#each LANGS as lang, index}
      <button type="button" class={['lang-opt', { active: index === selected }]} role="menuitem"
        onclick={() => choose(index)}>{lang.name}</button>
    {/each}
  </div>
</div>
