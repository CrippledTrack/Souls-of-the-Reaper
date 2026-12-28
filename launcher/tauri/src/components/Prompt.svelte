<script lang="ts">
  import { tick, type Snippet } from 'svelte';

  let { id, title, children }: {
    id: string; title: string; children: Snippet<[(value: boolean | null) => void]>;
  } = $props();
  let question = $state('');
  let resolve: ((choice: boolean | null) => void) | undefined;

  export function ask(text: string, focus: string) {
    question = text;
    tick().then(() => document.getElementById(focus)?.focus());
    return new Promise<boolean | null>(done => resolve = done);
  }

  function answer(choice: boolean | null) {
    question = '';
    resolve?.(choice);
    resolve = undefined;
  }
</script>

<div {id} class="panel" role="alertdialog" hidden={!question} aria-labelledby={id + 'Title'}>
  <h2 id={id + 'Title'}>{title}</h2>
  <p id={id + 'Text'}>{question}</p>
  <div class="acts">{@render children(answer)}</div>
</div>
