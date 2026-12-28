import { mount } from 'svelte';
import App from './App.svelte';
import './css/base.css';
import './css/panels.css';

export function start() {
  return mount(App, { target: document.body });
}
