// @ts-check
// Local profiles (Rust: game/profiles.rs). A profile is an XUID with a name;
// the XUID names its save folder, so renaming never moves or hides saves. Each
// build's save folder has its own profiles. Player 1 can choose here or in game.
// Joining players choose in game.


/** XAM keeps at most 15 bytes of a name. */
export const MAX_NAME_BYTES = 15;

/**
 * @param {import('./types').Context} ctx
 * @param {(question: string) => Promise<boolean | null>} confirm
 */
export function createProfiles(ctx, confirm) {
  const { settings, state, t } = ctx;
  /** @type {import('./types').Profile[]} */
  let list = [];
  /** @type {string | null | undefined} */
  let loadedFor;
  let note = '';
  let key = '';
  let pending = Promise.resolve();
  let loadError = '';
  let generation = 0;
  /** @param {string | null} buildId */
  async function load(buildId) {
    const request = ++generation;
    loadedFor = buildId;
    list = [];
    loadError = '';
    let found = [];
    if (buildId) {
      try { found = (await ctx.host.invoke('list_profiles', { settings, build: buildId })) ?? []; }
      catch (error) {
        if (request !== generation) return;
        loadError = ctx.describe(error);
        ctx.render();
        return;
      }
    }
    if (request !== generation) return;  // the build changed meanwhile
    list = found;
    // A profile this folder lacks (or none chosen yet) falls back to the first one.
    if (state.profile !== 'ingame' && !list.some(p => p.xuid === state.profile)) state.profile = list[0]?.xuid ?? '';
    ctx.render();
  }

  /**
   * The profiles of `buildId`'s save folder, loaded when the build changes.
   * @param {string | null} buildId
   */
  function follow(buildId) {
    const next = JSON.stringify([buildId, settings.userDataRoot, settings.userDataRootUpdate,
      settings.userDataRootDevelopment, settings.userDataRootUpdateDevelopment]);
    if (next !== key) {
      key = next;
      pending = load(buildId);
    }
  }

  async function ready() {
    await pending;
    if (loadError) throw loadError;
  }

  /**
   * Runs a profile command, then lists again (showing what went wrong, if anything).
   * @param {() => Promise<any>} action
   */
  async function change(action) {
    note = '';
    try {
      const result = await action();
      return result;
    } catch (error) {
      note = ctx.describe(error);
      return null;
    } finally {
      pending = load(loadedFor ?? null);
      await pending;
    }
  }

  /** @param {import('./types').Profile} profile */
  async function remove(profile) {
    const build = loadedFor;
    const yes = await confirm(t('profiles.deleteQuestion', { name: profile.name }));
    if (yes) await change(() => ctx.host.invoke('delete_profile', { settings, build, xuid: profile.xuid }));
  }

  /** @param {string} id @param {string} name */
  async function save(id, name) {
    if (id === 'new') {
      const made = await change(() => ctx.host.invoke('create_profile', { settings, build: loadedFor, name }));
      if (made) state.profile = made.xuid;
    } else {
      await change(() => ctx.host.invoke('rename_profile', { settings, build: loadedFor, xuid: id, name }));
    }
  }

  return { follow, ready, list: () => list, note: () => loadError || note, save, remove };
}
