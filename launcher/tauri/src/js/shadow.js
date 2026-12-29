// @ts-check
// Shadow changes the game's display before scaling its render targets.
// Keep the named choices stable in launcher.json when adding more presets.
/** @type {Record<string, [number, number]>} */
export const ASPECTS = {
  '16:9': [1280, 720],
  '16:10': [1280, 800],
  '4:3': [960, 720],
  '21:9': [1680, 720],
  '24:10': [1728, 720],
};

// Render height is independent of the dimensions used by the game for layout.
export const HEIGHTS = [720, 1080, 1440, 2160];

/** @param {import('./types').MenuState} state */
export function dynamicFloors(state) {
  const ceiling = state.shadowResolution;
  // Native is resolved by the host on Play. It also checks the floor there.
  return [720, 900, 1080, 1440, 2160].filter(height => !ceiling || height < ceiling);
}

/** @param {number} width @param {number} height */
export function validSize(width, height) {
  return width >= 640 && width <= 2048 && width % 2 === 0 &&
    height >= 480 && height <= 1536 && height % 2 === 0;
}

/**
 * Resolve Auto at launch so moving the launcher to another display works.
 * Use the same base size as a preset when the display matches it, otherwise
 * keep 720 lines where possible and round the other dimension to even pixels.
 * @param {import('./types').MenuState} state
 * @returns {[number, number]}
 */
export function shadowSize(state) {
  if (state.shadowAspect === 'custom') return [state.customWidth, state.customHeight];
  if (state.shadowAspect !== 'auto') return ASPECTS[state.shadowAspect];
  const { width, height } = window.screen;
  if (!width || !height) return ASPECTS['16:9'];
  const ratio = width / height;
  for (const size of Object.values(ASPECTS)) {
    if (Math.abs(size[0] / size[1] - ratio) < 0.002) return size;
  }
  const w = Math.max(640, Math.min(2048, Math.round(360 * ratio) * 2));
  const h = w === 640 || w === 2048 ? Math.round(w / ratio / 2) * 2 : 720;
  return validSize(w, h) ? [w, h] : ASPECTS['16:9'];
}
