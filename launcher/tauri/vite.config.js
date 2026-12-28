import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

export default defineConfig(({ mode }) => ({
  root: 'src',
  plugins: [svelte({ configFile: false })],
  server: { host: '127.0.0.1', port: 1420, strictPort: true },
  clearScreen: false,
  build: {
    target: ['chrome105', 'safari16'],
    emptyOutDir: true,
    outDir: mode === 'test' ? '../node_modules/.launcher-tests' : '../web-dist',
    // Each jsdom window needs its own copy of Svelte's browser runtime.
    ...(mode === 'test' && {
      lib: { entry: '../test/entry.js', name: 'Launcher', formats: ['iife'], fileName: () => 'page.js' },
      minify: false,
    }),
  },
}));
