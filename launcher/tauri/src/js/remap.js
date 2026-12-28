// @ts-check
// Remap Controls view: lists the actions and records a key for one on click.
// The bindings are not sent to the game yet; the in-game F4 menu sets them.


export const ACTIONS = ['moveUp', 'moveDown', 'moveLeft', 'moveRight', 'dpadUp', 'dpadDown', 'dpadLeft', 'dpadRight',
  'confirmA', 'cancelB', 'x', 'y', 'lb', 'rb', 'lt', 'rt', 'dodgeR3', 'inventory', 'pauseStart'];
/** @type {Record<string, string>} */
const DEFAULT_BINDS = {
  moveUp: 'W', moveDown: 'S', moveLeft: 'A', moveRight: 'D',
  dpadUp: 'Shift+Up', dpadDown: 'Shift+Down', dpadLeft: 'Shift+Left', dpadRight: 'Shift+Right',
  confirmA: 'Space / ;', cancelB: "Backspace / '", x: 'L', y: 'P', lb: '1', rb: '3', lt: 'Q / I', rt: 'E / O',
  dodgeR3: 'K', inventory: 'Z / Tab', pauseStart: 'X / Enter',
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
