// @ts-check
// Remap Controls view: lists the actions and records a key for one on click.
// The bindings are not sent to the game yet; the in-game F4 menu sets them.


export const ACTIONS = ['moveUp', 'moveDown', 'moveLeft', 'moveRight', 'dpadUp', 'dpadDown', 'dpadLeft', 'dpadRight',
  'confirmA', 'cancelB', 'x', 'y', 'lb', 'rb', 'lt', 'rt', 'dodgeR3', 'inventory', 'pauseStart'];
/** @type {Record<string, string>} */
const DEFAULT_BINDS = {
  moveUp: 'W', moveDown: 'S', moveLeft: 'A', moveRight: 'D',
  dpadUp: 'Up / M', dpadDown: 'Down', dpadLeft: 'Left', dpadRight: 'Right',
  confirmA: 'Space / Enter', cancelB: 'Shift', x: 'J', y: 'U', lb: 'O', rb: 'K', lt: 'H', rt: 'L',
  dodgeR3: 'V', inventory: 'Tab / I', pauseStart: 'Esc',
};
export const newBinds = () => ({ ...DEFAULT_BINDS });

/** @type {Record<string, string>} */
const KEY_NAMES = {
  ' ': 'Space', ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right',
  Enter: 'Enter', Escape: 'Esc', Shift: 'Shift', Control: 'Ctrl', Alt: 'Alt', Tab: 'Tab',
};
/** @param {KeyboardEvent} e */
export function keyLabel(e) {
  if (KEY_NAMES[e.key]) return KEY_NAMES[e.key];
  if (e.key.length === 1) return e.key.toUpperCase();
  return e.key;
}
