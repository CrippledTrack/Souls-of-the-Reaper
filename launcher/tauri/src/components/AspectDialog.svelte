<script lang="ts">
  import { validSize } from '../js/shadow.js';
  import type { Context } from '../js/types';

  let { ctx }: { ctx: Context } = $props();
  let dialog: HTMLDialogElement;
  let width = $state(1280);
  let height = $state(720);
  const valid = $derived(validSize(width, height));
  const t = $derived(ctx.t);

  export function open() {
    width = ctx.state.customWidth;
    height = ctx.state.customHeight;
    dialog.showModal();
  }

  function save(event: SubmitEvent) {
    event.preventDefault();
    if (!valid) return;
    Object.assign(ctx.state, { shadowAspect: 'custom', customWidth: width, customHeight: height });
    dialog.close();
    ctx.render();
  }
</script>

<dialog class="panel" bind:this={dialog} aria-labelledby="aspectTitle">
  <form onsubmit={save}>
    <h2 id="aspectTitle">{t('aspect.custom')}</h2>
    <p id="aspectHelp">{t('aspect.help')}</p>
    <div class="dimensions">
      <label>{t('aspect.width')} <input type="number" min="640" max="2048" step="2" required
        aria-describedby="aspectHelp" bind:value={width} /></label>
      <span aria-hidden="true">×</span>
      <label>{t('aspect.height')} <input type="number" min="480" max="1536" step="2" required
        aria-describedby="aspectHelp" bind:value={height} /></label>
    </div>
    <div class="acts">
      <button type="button" onclick={() => dialog.close()}>{t('common.cancel')}</button>
      <button type="submit" disabled={!valid}>{t('common.save')}</button>
    </div>
  </form>
</dialog>

<style>
  dialog.panel { position: fixed; inset: 0; margin: auto; width: min(360px, 90vw); height: fit-content; }
  dialog::backdrop { background: rgba(0, 0, 0, .65); }
  .dimensions { display: grid; grid-template-columns: 1fr auto 1fr; gap: 10px; align-items: center; }
  .dimensions span { padding-top: 18px; color: var(--brass); }
</style>
