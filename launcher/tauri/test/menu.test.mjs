// Main menu rows: which are offered per platform, build and renderer, and what they send.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { tick, BUILDS, SHADOW_BUILD, page, tauriPage } from './harness.mjs';

test('Linux shows Vulkan rows and hides D3D12-only options', () => {
  const { rows } = tauriPage();
  assert.deepEqual(rows().map(r => r.label),
    ['Game Version', 'Render Path', 'Frame Rate', 'VSync', 'Internal Resolution', 'Display', 'Mouse', 'Profile', 'Manage Profiles', 'Remap Controls ›']);
  assert.equal(rows()[1].value, 'FBO');
  assert.equal(rows()[2].value, '120 FPS');
  assert.equal(rows()[3].value, 'Auto');
});

test('macOS uses the SDK Vulkan path', async () => {
  const { rows, doc, click, calls } = tauriPage({ platform: 'macos', builds: [SHADOW_BUILD], saved: { res: -1, display: -1, vkpath: 0 } });
  const labels = rows().map(r => r.label);
  assert.ok(!labels.includes('Renderer') && labels.includes('Render Path'));
  assert.ok(labels.includes('Internal Resolution') && !labels.includes('Image Scaling'), labels.join());
  click(doc.getElementById('playBtn'));
  await tick();
  const options = calls.find(c => c.command === 'launch_game').args.options;
  assert.equal(options.shadow, undefined);
  assert.equal(options.backend, 'vulkan');
});

test('Windows keeps the D3D12 rows and adds the build selector', () => {
  const { rows } = tauriPage({ platform: 'windows' });
  assert.deepEqual(rows().map(r => r.label).slice(0, 6),
    ['Game Version', 'Renderer', 'Render Path', 'Frame Rate', 'VSync', 'Internal Resolution']);
  assert.equal(rows()[1].value, 'D3D12');
});

test('Windows can switch to Vulkan, which swaps in the Vulkan rows and is sent on Play', async () => {
  const { rows, row, next, doc, click, calls } = tauriPage({ platform: 'windows' });
  next('Renderer');
  assert.equal(row('Renderer').value, 'Vulkan');
  assert.deepEqual(rows().map(r => r.label).slice(0, 5), ['Game Version', 'Renderer', 'Render Path', 'Frame Rate', 'VSync']);
  assert.equal(row('Render Path').value, 'FBO');
  click(doc.getElementById('playBtn'));
  await tick();
  const options = calls.find(c => c.command === 'launch_game').args.options;
  assert.equal(options.backend, 'vulkan');
  assert.equal(options.vkPath, 'fbo');
  // Vulkan now gets the frame cap too; Auto VSync is off above 60 FPS.
  assert.equal(options.fps, 120);
  assert.equal(options.vsync, false);
  assert.equal(calls.find(c => c.command === 'launch_game').args.settings.uiState.backend, 1);
});

test('30 FPS is offered on every renderer, and older saved frame rates keep their value', async () => {
  for (const platform of ['linux', 'windows', 'macos']) {
    const builds = platform === 'macos' ? [SHADOW_BUILD] : BUILDS;
    const launchWith = async saved => {
      const page = tauriPage({ platform, builds, saved: { res: -1, display: -1, ...saved } });
      page.click(page.doc.getElementById('playBtn'));
      await tick();
      return page.calls.find(c => c.command === 'launch_game').args;
    };
    const at30 = await launchWith({ fps: 0, fpsVersion: 2 });
    assert.equal(at30.options.fps, 30, platform);
    assert.equal(at30.options.vsync, true, `${platform}: Auto VSync is on at 30 FPS`);
    assert.equal(at30.settings.uiState.fpsVersion, 2);
    // Saved before 30 FPS was added: index 1 was 120 there, and still is.
    assert.equal((await launchWith({ fps: 1 })).options.fps, 120, `${platform}: older save`);
    assert.equal((await launchWith({ fps: 3 })).options.fps, 240, `${platform}: older 240 save`);
  }
  // D3D12 ROV always started at 30: its saved index is left alone.
  const rov = tauriPage({ platform: 'windows', saved: { res: -1, display: -1, path: 0, fps: 1 } });
  assert.equal(rov.row('Frame Rate').value, '60 FPS');
});

test('VSync Auto follows the frame cap on both renderers; On and Off override it', async () => {
  for (const backend of [0, 1]) {
    const launchWith = async saved => {
      const page = tauriPage({ platform: 'windows', saved: { backend, ...saved } });
      page.click(page.doc.getElementById('playBtn'));
      await tick();
      return page.calls.find(c => c.command === 'launch_game').args;
    };
    const at60 = await launchWith({ path: 1, fps: 0 });
    assert.equal(at60.options.fps, 60);
    assert.equal(at60.options.vsync, true, `backend ${backend}: Auto is on at 60 FPS`);
    assert.equal((await launchWith({ path: 1, fps: 1 })).options.vsync, false, 'Auto is off above 60 FPS');
    assert.equal((await launchWith({ path: 1, fps: 1, vsyncMode: 1 })).options.vsync, true, 'On');
    assert.equal((await launchWith({ path: 1, fps: 0, vsyncMode: 0 })).options.vsync, false, 'Off');
    // The older on/off key (only Vulkan showed it) no longer decides anything.
    const legacy = await launchWith({ path: 1, fps: 1, vsync: 1 });
    assert.equal(legacy.options.vsync, false);
    assert.equal(legacy.settings.uiState.vsyncMode, -1);
  }
});

test('Extras builds offer In-game resolution and display; normal builds do not', () => {
  const { row, next } = tauriPage();
  assert.equal(row('Internal Resolution').value, '1×', 'normal build falls back to an explicit scale');
  assert.equal(row('Display').value, 'Fullscreen');
  next('Game Version');
  assert.equal(row('Game Version').value, 'Update + Extras');
  assert.equal(row('Internal Resolution').value, 'In-game');
  assert.equal(row('Display').value, 'In-game');
  next('Internal Resolution');
  assert.equal(row('Internal Resolution').value, '1×');
});

test('Button Icons is only offered for Extras builds, is saved, and is sent on Play', async () => {
  const normal = tauriPage();
  assert.equal(normal.row('Button Icons'), undefined, 'normal builds have no such cvar');
  normal.click(normal.doc.getElementById('playBtn'));
  await tick();
  assert.equal(normal.calls.find(c => c.command === 'launch_game').args.options.glyphs, 'xbox');

  const { doc, click, row, next, calls } = tauriPage();
  next('Game Version');
  assert.equal(row('Game Version').value, 'Update + Extras');
  assert.equal(row('Button Icons').value, 'Auto', 'fresh installs pick the prompts from the controller');
  next('Button Icons');
  assert.equal(row('Button Icons').value, 'Xbox');
  next('Button Icons');
  assert.equal(row('Button Icons').value, 'PlayStation');
  click(doc.getElementById('playBtn'));
  await tick();
  const launch = calls.find(c => c.command === 'launch_game');
  assert.equal(launch.args.options.glyphs, 'playstation');
  assert.equal(launch.args.settings.uiState.glyphs, 1);

  // Switching back to a normal build never sends the extras-only choice.
  next('Game Version');
  assert.equal(row('Button Icons'), undefined);
  click(doc.getElementById('playBtn'));
  await tick();
  assert.equal(calls.filter(c => c.command === 'launch_game').at(-1).args.options.glyphs, 'xbox');
});

test('Button Icons Auto follows the controller and is sent as auto', async () => {
  const { doc, click, row, next, calls } = tauriPage({ saved: { build: 'update-extras', glyphs: 1 } });
  next('Button Icons');
  assert.equal(row('Button Icons').value, 'Auto');
  click(doc.getElementById('playBtn'));
  await tick();
  const launch = calls.find(c => c.command === 'launch_game');
  assert.equal(launch.args.options.glyphs, 'auto');
  assert.equal(launch.args.settings.uiState.glyphs, 2);
});

test('The saved Button Icons choice is restored with the other menu state', () => {
  const { row } = tauriPage({ saved: { res: -1, display: -1, build: 'update-extras', glyphs: 1 } });
  assert.equal(row('Button Icons').value, 'PlayStation');
});

test('Saved Shadow selections use SDK defaults and never send patched flags', async () => {
  const p = tauriPage({ builds: [SHADOW_BUILD], saved: { vkpath: 2, backend: 2, shres: 3 } });
  assert.equal(p.row('Render Path').value, 'FBO');
  p.next('Render Path');
  assert.equal(p.row('Render Path').value, 'FSI');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const { options } = p.calls.find(c => c.command === 'launch_game').args;
  assert.equal(options.vkPath, 'fsi');
  assert.ok(!Object.keys(options).some(k => k.startsWith('shadow') || k === 'present'));
  const win = tauriPage({ platform: 'windows', saved: { backend: 2 } });
  assert.equal(win.row('Renderer').value, 'D3D12');
});

test('Button Icons is left out for extras builds from releases before it', async () => {
  const stable = { id: 'update-extras', label: 'Update + Extras (beta-1.4)', update: true, extras: true, glyphs: false, executable: '/s/diablo3' };
  const { rows, doc, click, calls } = tauriPage({ builds: [stable], saved: { res: -1, display: -1, glyphs: 1 } });
  assert.ok(!rows().some(r => r.label === 'Button Icons'));
  assert.ok(rows().some(r => r.label === 'Internal Resolution'), 'the other extras rows stay');
  click(doc.getElementById('playBtn'));
  await tick();
  assert.equal(calls.find(c => c.command === 'launch_game').args.options.glyphs, 'xbox');
});

test('Keyboard navigation, remap capture and reset survive Svelte view changes', async () => {
  const { doc, row, click } = tauriPage();
  const press = async key => {
    doc.activeElement.dispatchEvent(new doc.defaultView.KeyboardEvent('keydown', { key, bubbles: true }));
    await tick();
  };
  assert.equal(doc.activeElement, row('Game Version').row);
  await press('ArrowRight');
  assert.equal(row('Game Version').value, 'Update + Extras');
  row('Remap Controls ›').row.focus();
  await press('Enter');
  assert.equal(doc.activeElement, row('‹ Back').row);
  click(row('Move Up').row);
  assert.equal(row('Move Up').value, 'Press a key…');
  await press('q');
  assert.equal(row('Move Up').value, 'Q');
  click(row('Move Up').row);
  await press('Escape');
  assert.equal(row('Move Up').value, 'Q');
  click(row('Reset to Default').row);
  assert.equal(row('Move Up').value, 'W');
  click(row('‹ Back').row);
  assert.equal(doc.activeElement, row('Remap Controls ›').row);
});

test('Linux selects Shadow and comparison per available host, keeping stock as default', async () => {
  const dual = { ...BUILDS[1], shadowExecutable: '/r/shadow/diablo3' };
  const p = tauriPage({ builds: [dual, BUILDS[0]] });
  assert.equal(p.row('Renderer').value, 'Vulkan');
  p.next('Renderer');
  assert.equal(p.row('Renderer').value, 'Shadow');
  assert.equal(p.row('Render Path'), undefined);
  p.next('Game Version');
  assert.equal(p.row('Renderer'), undefined);
  assert.ok(p.row('Render Path'));
  p.next('Game Version');
  assert.equal(p.row('Renderer').value, 'Shadow');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const { options, settings } = p.calls.find(c => c.command === 'launch_game').args;
  assert.equal(options.backend, 'shadow');
  assert.equal(options.build, dual.id);
  const restored = tauriPage({ builds: [dual], saved: settings.uiState });
  assert.equal(restored.row('Renderer').value, 'Shadow');
  restored.next('Renderer');
  assert.equal(restored.row('Renderer').value, 'Side by side');
  assert.ok(restored.row('Render Path'));
  restored.click(restored.doc.getElementById('playBtn'));
  await tick();
  assert.equal(restored.calls.find(c => c.command === 'launch_game').args.options.backend, 'compare');
});

test('A Shadow-only host offers Shadow and comparison without a stock executable', () => {
  const p = tauriPage({ builds: [{ ...BUILDS[0], shadowExecutable: BUILDS[0].executable }] });
  assert.equal(p.row('Renderer').value, 'Shadow');
  p.next('Renderer');
  assert.equal(p.row('Renderer').value, 'Side by side');
  p.next('Renderer');
  assert.equal(p.row('Renderer').value, 'Shadow');
});

test('Only one tooltip opens, fits the viewport and dismisses with Escape', async () => {
  const { doc, row, dom } = tauriPage({ platform: 'windows' });
  const visible = () => doc.querySelectorAll('[role=tooltip].visible');
  assert.equal(visible().length, 0);
  const first = row('Game Version').row;
  const second = row('Renderer').row;
  for (const [el, top] of [[first, 18], [second, 140]]) {
    const tip = el.querySelector('.tip');
    assert.equal(el.getAttribute('aria-describedby'), tip.id);
    el.getBoundingClientRect = () => ({ left: 70, right: 430, top, bottom: top + 38 });
    Object.defineProperty(tip, 'offsetHeight', { value: 65 });
  }
  first.dispatchEvent(new dom.window.MouseEvent('pointerover', { bubbles: true }));
  assert.equal(visible().length, 1);
  assert.ok(parseInt(visible()[0].style.top) > 56);
  first.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
  await tick();
  assert.equal(doc.activeElement, second);
  assert.equal(visible().length, 1);
  assert.equal(visible()[0], second.querySelector('.tip'));
  assert.ok(parseInt(visible()[0].style.top) + 65 < 140);
  second.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(visible().length, 0);
});

test('Shadow and comparison use the detected host on Windows and macOS', async () => {
  for (const platform of ['windows', 'macos']) {
    const dual = { ...BUILDS[1], shadowExecutable: '/shadow/diablo3' };
    const p = tauriPage({ platform, builds: [dual] });
    if (platform === 'windows') {
      assert.equal(p.row('Renderer').value, 'D3D12');
      p.next('Renderer');
    }
    assert.equal(p.row('Renderer').value, 'Vulkan');
    p.next('Renderer');
    assert.equal(p.row('Renderer').value, 'Shadow');
    assert.equal(p.row('Render Path'), undefined);
    p.next('Renderer');
    assert.equal(p.row('Renderer').value, 'Side by side');
    assert.equal(p.row('Render Path').value, 'FBO');
    p.click(p.doc.getElementById('playBtn'));
    await tick();
    assert.equal(p.calls.find(c => c.command === 'launch_game').args.options.backend, 'compare');
    const only = tauriPage({ platform, builds: [{ ...dual, executable: dual.shadowExecutable }] });
    assert.equal(only.row('Renderer').value, 'Shadow');
    assert.equal(only.row('Render Path'), undefined);
  }
});

test('Invalid language and D3D12 path from stale settings fall back safely', async () => {
  const p = tauriPage({ platform: 'windows', saved: { lang: -1, path: 3 } });
  assert.equal(p.row('Render Path').value, 'RTV');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  assert.equal(p.calls.find(c => c.command === 'launch_game').args.options.lang, 0);
});
