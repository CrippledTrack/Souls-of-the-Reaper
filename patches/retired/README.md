# Pre-0.16 patch references

These files are snapshots from commit ec1b4d9. The SDK build only applies
[the active series](../rexglue-016/). Keep these references out of that
directory. They target an older SDK and may depend on each other.

| Reference | Migration status or remaining work |
| --- | --- |
| common/rexglue-profiles.patch and profiles/ | [0.16 local profiles](../rexglue-016/user-profiles.patch) handles selection, four users and per-user content |
| common/rexglue-username.patch | Standalone naming and old profile migration behavior |
| common/rexglue-player-one.patch | Migrated to [player-one.patch](../rexglue-016/player-one.patch) |
| common/rexglue-keyboard.patch | Default bindings, chords and focus changes |
| common/rexglue-object-reference.patch | Enumerator lifetime during character creation |
| common/rexglue-frame-limit.patch | Guest swap pacing and telemetry |
| common/rexglue-registration.patch | Batch code generation performance |
| linux/rexglue-present-effects.patch | FSR and CAS presentation |
| windows/rexglue-windows.patch and windows/src/ | D3D12 resolve behavior, XAM content, task lifetime and diagnostics |
