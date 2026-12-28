<script lang="ts">
  import type { Snippet } from 'svelte';
  let { label, tip, value, rowKey, xuid, active, nav, back, listening, cycle, activate, focus, children }: {
    label: string; tip?: string; value?: string; rowKey?: string; xuid?: string;
    active?: boolean; nav?: boolean; back?: boolean; listening?: boolean;
    cycle?: (direction: number) => void; activate: () => void;
    focus?: () => void; children?: Snippet;
  } = $props();

  function keydown(e: KeyboardEvent) {
    if (e.key === 'ArrowLeft' && cycle) cycle(-1);
    else if (e.key === 'ArrowRight' && cycle) cycle(1);
    else if (e.key === ' ' || e.key === 'Enter') activate();
    else return;
    e.preventDefault();
  }
</script>

<div class={['opt-row', { active, nav, back }]} role="button" tabindex="0" data-key={rowKey} data-xuid={xuid}
  aria-label={value ? label + ', ' + value : label} aria-describedby={tip ? 'tip-' + rowKey : undefined}
  onfocus={focus} onclick={activate} onkeydown={keydown}>
  <span class="frame-band"></span>
  <span class="opt-label">{label}</span>
  {#if tip}<span class="tip" role="tooltip" id="tip-{rowKey}">{tip}</span>{/if}
  {#if cycle}
    <div class="cycler">
      <button class="arw" data-a="l" tabindex="-1" aria-label="previous"
        onclick={e => { e.stopPropagation(); cycle?.(-1); }}>‹</button><span class="opt-val">{value}</span><button class="arw" data-a="r" tabindex="-1" aria-label="next"
        onclick={e => { e.stopPropagation(); cycle?.(1); }}>›</button>
    </div>
  {:else if value !== undefined}
    <span class={['opt-val', { listening }]}>{value}</span>
  {/if}
  {@render children?.()}
</div>
