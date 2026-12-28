import { on } from 'svelte/events';

// The rows scroll inside the plaque. Keep a single hint in viewport coordinates
// so the first and last rows can use the space outside the scroll area.
export function menuHints(menu: HTMLElement) {
  let current: HTMLElement | null = null;
  let keyboard = false;

  function hide() {
    current?.classList.remove('visible');
    current = null;
  }

  function show(target: EventTarget | null) {
    const row = target instanceof Element ? target.closest<HTMLElement>('.opt-row') : null;
    const tip = row?.querySelector<HTMLElement>('.tip');
    if (tip === current) return;
    hide();
    if (!row || !tip) return;

    const rect = row.getBoundingClientRect();
    const gap = 6;
    const above = rect.top - gap - tip.offsetHeight;
    const top = above >= gap ? above : rect.bottom + gap;
    tip.style.top = Math.max(gap, Math.min(top, window.innerHeight - tip.offsetHeight - gap)) + 'px';
    tip.style.left = (rect.left + rect.right) / 2 + 'px';
    tip.classList.add('visible');
    current = tip;
  }

  function keydown(event: KeyboardEvent) {
    keyboard = ['Tab', 'ArrowUp', 'ArrowDown'].includes(event.key);
    if (!keyboard) hide();
    const row = event.target;
    if (!(row instanceof HTMLElement) || !row.matches('.opt-row') || !menu.contains(row)) return;
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    const rows = Array.from(menu.querySelectorAll<HTMLElement>('.opt-row'));
    const next = rows.indexOf(row) + (event.key === 'ArrowDown' ? 1 : -1);
    rows[next]?.focus();
  }

  const unsubscribe = [
    on(document, 'keydown', keydown, { capture: true }),
    on(document, 'pointerdown', () => { keyboard = false; hide(); }, { capture: true }),
    on(menu, 'pointerover', event => { keyboard = false; show(event.target); }),
    on(menu, 'pointerleave', hide),
    on(menu, 'focusin', event => { if (keyboard) show(event.target); }),
    on(menu, 'focusout', hide),
    on(menu, 'scroll', hide),
    on(window, 'resize', hide),
    on(window, 'blur', hide),
  ];
  return () => unsubscribe.forEach(stop => stop());
}
