// @ts-check
// Local profiles (Rust: game/profiles.rs). A profile is an XUID with a name;
// the XUID names its save folder, so renaming never moves or hides saves. Each
// build's save folder has its own profiles. Player 1 plays the one chosen on the
// main screen; players who join pick theirs in game. The Profiles view makes,
// renames and deletes them (deleting only here, never in game).


/** XAM keeps at most 15 bytes of a name. */
export const MAX_NAME_BYTES = 15;
/** The Profile row's choice to let the game ask Player 1 (SOTR_PROFILE left empty). */
export const IN_GAME = 'ingame';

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
  /** @param {string | null} buildId */
  async function load(buildId) {
    loadedFor = buildId;
    let found = [];
    if (buildId) {
      try { found = (await ctx.host.invoke('list_profiles', { settings, build: buildId })) ?? []; }
      catch (error) { note = ctx.describe(error); }
    }
    if (loadedFor !== buildId) return;  // the build changed meanwhile
    list = found;
    // A profile this folder lacks (or none chosen yet) falls back to the first one.
    if (state.profile !== IN_GAME && !list.some(p => p.xuid === state.profile)) state.profile = list[0]?.xuid ?? IN_GAME;
    ctx.render();
  }

  /**
   * The profiles of `buildId`'s save folder, loaded when the build changes.
   * @param {string | null} buildId
   */
  function follow(buildId) { if (buildId !== loadedFor) load(buildId); }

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
      const buildId = loadedFor ?? null;
      loadedFor = undefined;
      await load(buildId);
    }
  }

  /** @param {import('./types').Profile} profile */
  async function remove(profile) {
    const yes = await confirm(t('profiles.deleteQuestion', { name: profile.name }));
    if (yes) await change(() => ctx.host.invoke('delete_profile', { settings, build: loadedFor, xuid: profile.xuid }));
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

  return { follow, list: () => list, note: () => note, save, remove };
}
