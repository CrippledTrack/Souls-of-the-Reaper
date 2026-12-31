<script lang="ts">
  import { tick, type Snippet } from 'svelte';

  type Choice = string | boolean | null;
  let { id, title, opened = $bindable(false), children }: {
    id: string; title: string; opened?: boolean; children: Snippet<[(value: Choice) => void]>;
  } = $props();
  let question = $state('');
  let resolve: ((choice: Choice) => void) | undefined;

  export function ask(text: string, focus: string) {
    if (resolve) {
      const previous = resolve;
      resolve = undefined;
      previous(null);
    }
    question = text;
    opened = true;
    tick().then(() => document.getElementById(focus)?.focus());
    return new Promise<Choice>(done => resolve = done);
  }

  export function cancel() {
    if (question) answer(null);
  }

  function answer(choice: Choice) {
    question = '';
    opened = false;
    resolve?.(choice);
    resolve = undefined;
  }
</script>

<div {id} class="panel" role="alertdialog" aria-modal="true" hidden={!question} aria-labelledby={id + 'Title'}>
  <h2 id={id + 'Title'}>{title}</h2>
  <p id={id + 'Text'}>{question}</p>
  <div class="acts">{@render children(answer)}</div>
</div>
