// Main menu rows: which are offered per platform, build and renderer, and what they send.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { tick, BUILDS, SHADOW_BUILD, page, tauriPage } from './harness.mjs';

test('Linux shows Vulkan rows and hides D3D12-only options', () => {
  const { rows } = tauriPage();
  assert.deepEqual(rows().map(r => r.label),
    ['Game Version', 'Render Path', 'Frame Rate', 'VSync', 'Internal Resolution', 'Display', 'Mouse', 'Profile', 'Manage Profiles', 'Remap Controls ›', 'Advanced ›']);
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

test('Shadow restores the selected game shape without applying it to other renderers', async () => {
  const dual = { ...BUILDS[1], shadowExecutable: '/shadow/diablo3' };
  const p = tauriPage({ builds: [dual, BUILDS[0]] });
  assert.equal(p.row('Aspect Ratio'), undefined);
  p.next('Renderer');
  assert.equal(p.row('Aspect Ratio').value, '16:9');
  p.next('Aspect Ratio');
  assert.equal(p.row('Aspect Ratio').value, '16:10');
  p.next('Game Version');
  assert.equal(p.row('Aspect Ratio'), undefined);
  p.next('Game Version');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const { options, settings } = p.calls.find(c => c.command === 'launch_game').args;
  assert.deepEqual([...options.shadowSize], [1280, 800]);
  assert.equal(options.resScale, 0);
  const restored = tauriPage({ builds: [dual], saved: settings.uiState });
  assert.equal(restored.row('Aspect Ratio').value, '16:10');
  for (const backend of ['compare', 'vulkan']) {
    restored.next('Renderer');
    assert.equal(restored.row('Aspect Ratio'), undefined);
    restored.click(restored.doc.getElementById('playBtn'));
    await tick();
    const args = restored.calls.filter(c => c.command === 'launch_game').at(-1).args;
    assert.equal(args.options.backend, backend);
    assert.equal(args.options.shadowSize, undefined);
    assert.equal(args.settings.uiState.shadowAspect, '16:10');
  }
});

test('Shadow defaults to Native and keeps stock scale separate, including side by side', async () => {
  const builds = [{ ...BUILDS[1], shadowExecutable: '/shadow/diablo3' }];
  const p = tauriPage({ builds, saved: { res: 2 } });
  assert.equal(p.row('Internal Resolution').value, '3×');
  assert.equal(p.row('Shadow Resolution'), undefined);
  p.next('Renderer');
  assert.equal(p.row('Internal Resolution'), undefined);
  assert.equal(p.row('Shadow Resolution').value, 'Native');
  assert.equal(p.row('Dynamic Resolution').value, 'Off');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const first = p.calls.find(c => c.command === 'launch_game').args.options;
  assert.equal(first.shadowHeight, 0);
  assert.equal(first.shadowMinHeight, 0);
  assert.equal(first.resScale, 0);
  p.next('Shadow Resolution');
  assert.equal(p.row('Shadow Resolution').value, '720p');
  assert.equal(p.row('Dynamic Resolution'), undefined);
  p.next('Shadow Resolution');
  p.next('Dynamic Resolution');
  assert.equal(p.row('Dynamic Resolution').value, '720p min');
  p.next('Dynamic Resolution');
  p.next('Renderer');
  assert.equal(p.row('Internal Resolution').value, '3×');
  assert.equal(p.row('Shadow Resolution').value, '1080p');
  assert.equal(p.row('Dynamic Resolution').value, '900p min');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const { settings, options } = p.calls.filter(c => c.command === 'launch_game').at(-1).args;
  assert.equal(options.backend, 'compare');
  assert.equal(options.resScale, 3);
  assert.equal(options.shadowHeight, 1080);
  assert.equal(options.shadowMinHeight, 900);
  const restored = tauriPage({ builds, saved: settings.uiState });
  assert.equal(restored.row('Dynamic Resolution').value, '900p min');
  restored.next('Renderer');
  assert.equal(restored.row('Shadow Resolution'), undefined);
  assert.equal(restored.row('Dynamic Resolution'), undefined);
  restored.click(restored.doc.getElementById('playBtn'));
  await tick();
  const stock = restored.calls.find(c => c.command === 'launch_game').args.options;
  assert.equal(stock.resScale, 3);
  assert.equal(stock.shadowHeight, undefined);
  assert.equal(stock.shadowMinHeight, undefined);
});

test('Shadow Resolution wraps between Native and 2160p without opening an editor', async () => {
  const builds = [{ ...BUILDS[0], shadowExecutable: BUILDS[0].executable }];
  const p = tauriPage({ builds, saved: { shadowAspect: 'custom', customWidth: 1440, customHeight: 960 } });
  const resolution = () => p.row('Shadow Resolution');
  assert.equal(resolution().value, 'Native');
  for (const preset of [720, 1080, 1440, 2160]) {
    p.next('Shadow Resolution');
    assert.equal(resolution().value, preset + 'p');
  }
  p.next('Shadow Resolution');
  assert.equal(resolution().value, 'Native');
  p.click(resolution().row.querySelector('[data-a="l"]'));
  assert.equal(resolution().value, '2160p');
  p.click(resolution().row);
  assert.equal(resolution().value, 'Native');
  assert.equal(p.doc.querySelector('dialog[open]'), null);
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const { settings, options } = p.calls.find(c => c.command === 'launch_game').args;
  assert.equal(options.shadowHeight, 0);
  assert.equal(settings.uiState.shadowResolution, 0);
  assert.deepEqual([...options.shadowSize], [1440, 960]);
});

test('Shadow skips a saved dynamic minimum that is too high for the selected resolution', async () => {
  const builds = [{ ...BUILDS[0], shadowExecutable: BUILDS[0].executable }];
  const p = tauriPage({ builds, saved: { shadowResolution: 1080, shadowMinHeight: 1080 } });
  assert.equal(p.row('Dynamic Resolution').value, 'Off');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  assert.equal(p.calls.find(c => c.command === 'launch_game').args.options.shadowMinHeight, 0);
});

test('Auto uses the display at Play and rejects unavailable or invalid sizes', async () => {
  const builds = [{ ...BUILDS[0], shadowExecutable: BUILDS[0].executable }];
  const p = tauriPage({ builds, saved: { shadowAspect: 'auto' } });
  assert.equal(p.row('Aspect Ratio').value, 'Auto');
  for (const [width, height, expected] of [[0, 0, [1280, 720]], [2560, 1600, [1280, 800]],
    [3440, 1440, [1720, 720]], [3840, 2160, [1280, 720]], [1200, 800, [1080, 720]]]) {
    Object.defineProperty(p.dom.window, 'screen', { configurable: true, value: { width, height } });
    p.click(p.doc.getElementById('playBtn'));
    await tick();
    const args = p.calls.filter(c => c.command === 'launch_game').at(-1).args;
    assert.deepEqual([...args.options.shadowSize], expected);
    assert.equal(args.settings.uiState.shadowAspect, 'auto');
  }
  for (const saved of [{ shadowAspect: 'invalid' }, { shadowAspect: 'custom', customWidth: 3000 }])
    assert.equal(tauriPage({ builds, saved }).row('Aspect Ratio').value, '16:9');
});

test('Custom Shadow dimensions are editable and checked before Play', async () => {
  const builds = [{ ...BUILDS[0], shadowExecutable: BUILDS[0].executable }];
  const p = tauriPage({ builds });
  const dialog = p.doc.querySelector('dialog');
  // jsdom has no native dialog methods.
  dialog.showModal = () => dialog.open = true;
  dialog.close = () => dialog.open = false;
  for (const ratio of ['16:10', '4:3', '21:9', '24:10', 'Auto']) {
    p.next('Aspect Ratio');
    assert.equal(p.row('Aspect Ratio').value, ratio);
  }
  p.next('Aspect Ratio');
  assert.equal(dialog.open, true);
  p.click(dialog.querySelector('[type=button]'));
  assert.equal(p.row('Aspect Ratio').value, 'Auto');
  p.next('Aspect Ratio');
  const [width, height] = dialog.querySelectorAll('input');
  const save = dialog.querySelector('[type=submit]');
  for (const [w, h, disabled] of [[640, 479, true], [1279, 800, true], [2050, 800, true], [1440, 960, false]]) {
    width.value = String(w);
    height.value = String(h);
    for (const input of [width, height]) input.dispatchEvent(new p.dom.window.Event('input', { bubbles: true }));
    await tick();
    assert.equal(save.disabled, disabled);
  }
  p.click(save);
  assert.equal(dialog.open, false);
  assert.equal(p.row('Aspect Ratio').value, '1440×960…');
  p.click(p.doc.getElementById('playBtn'));
  await tick();
  const args = p.calls.find(c => c.command === 'launch_game').args;
  assert.deepEqual([...args.options.shadowSize], [1440, 960]);
  assert.equal(tauriPage({ builds, saved: args.settings.uiState }).row('Aspect Ratio').value, '1440×960…');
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
