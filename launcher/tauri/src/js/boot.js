import { start } from '../main';

// Browser-only Vite preview. Tauri always supplies its own commands and data.
if (import.meta.env.DEV && !window.__TAURI__) {
  window.LAUNCHER_CAPS = {
    platform: 'linux', backends: ['vulkan'], defaults: {}, canBuild: true,
    builds: [
      { id: 'base', label: 'Base', update: false, extras: false, executable: 'diablo3' },
      { id: 'update-extras', label: 'Update + Extras', update: true, extras: true, glyphs: true, executable: 'diablo3', shadowExecutable: 'shadow/diablo3' },
    ],
  };
  window.LAUNCHER_CAPS.localProfiles = true;
  window.__TAURI__ = {
    event: { listen: async () => () => {} },
    core: {
      async invoke(command) {
        if (command === 'list_profiles') return [];
        if (command === 'check_build_tools') return null;
        throw new Error('Browser preview. Run npm run dev for desktop actions.');
      },
    },
  };
}

start();
