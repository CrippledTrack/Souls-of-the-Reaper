<script lang="ts">
  import type { Context, ProfilesView } from '../js/types';
  import { MAX_NAME_BYTES } from '../js/profiles.js';
  import MenuRow from './MenuRow.svelte';

  let { ctx, profiles }: { ctx: Context; profiles: ProfilesView } = $props();
  const { t, state: choices } = $derived(ctx);
  let editing = $state('');
  const entries = $derived([...profiles.list(), { xuid: 'new', name: '' }]);

  function finish(input: HTMLInputElement, original: string, keep: boolean) {
    const id = editing;
    editing = '';
    if (id && keep && input.value.trim() && input.value.trim() !== original)
      void profiles.save(id, input.value);
  }
</script>

<MenuRow label={t('remap.back')} nav back activate={() => { choices.view = 'main'; ctx.render(); }} />
<div class="subhead">{t('profiles.header')}</div>
{#each entries as profile}
  <MenuRow label={profile.xuid === 'new' ? t('profiles.new') : editing === profile.xuid ? '' : profile.name}
    nav={profile.xuid === 'new'} xuid={profile.xuid} activate={() => editing = profile.xuid}>
    {#if editing === profile.xuid}
      <input class="opt-name" type="text" maxlength={MAX_NAME_BYTES} spellcheck="false"
        value={profile.name} placeholder={t('profiles.namePlaceholder')} aria-label={t('profiles.name')}
        {@attach focusInput} onclick={e => e.stopPropagation()}
        onkeydowncapture={e => {
          e.stopPropagation();
          if (e.key === 'Enter' || e.key === 'Escape') finish(e.currentTarget, profile.name, e.key === 'Enter');
        }}
        onblur={e => finish(e.currentTarget, profile.name, true)} />
    {:else if profile.xuid !== 'new'}
      <span class="prof-acts">
        <button type="button" class="prof-act" tabindex="-1"
          onclick={e => { e.stopPropagation(); editing = profile.xuid; }}>{t('profiles.rename')}</button>
        <button type="button" class="prof-act" tabindex="-1"
          onclick={e => { e.stopPropagation(); profiles.remove(profile); }}>{t('profiles.delete')}</button>
      </span>
    {/if}
  </MenuRow>
{/each}
<div class="hint">{profiles.note() || t('profiles.hint')}</div>

<script module lang="ts">
  function focusInput(input: HTMLInputElement) { input.focus({ preventScroll: true }); }
</script>
