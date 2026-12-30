# USA Title Update

This build targets the verified update for title `394F07D4`, media `38E299CD`.
The package version is `2`; the executable changes from `0x2` to `0x202`
(displayed by ReXGlue as `0.0.2.2`). Native compilation does not establish
gameplay compatibility.

| Input | SHA-256 |
| --- | --- |
| Original `Default.xex` | `cc918a70940517f974d0fd60d4936c8236e8dc21130cf4a8b8ae915451c289ef` |
| update package | `faf9feaa28e75035e61a960231d2c27f0bed3b7676db65747fa25352f19bddf3` |
| Patched `Default.xex` | `447652ffa8abe4c7b8bed590a3887efc23e1181fd836b7a3192b8a2a37ddf80f` |

## Game folder layout

By default the update is a small overlay inside the base game folder: `game/update/` holds
the patched `Default.xex`, the four update CPKs and `applied-update-manifest.json`
(about 27 MB). `game/` stays the unmodified disc and is the game root; `game/update`
is mounted as `update:`, and update builds load `game:\update\Default.xex` when it
exists. Create it with `scripts/build_client.py`, or with
`scripts/stage_title_update.py --base game --update ... --patcher ...` (no
`--output`). Pass `--game-dir game` wherever an update command takes `--game-dir`.

The older layout, a complete separately staged folder (`--output`, or
`build_client.py --game-dir-update`), is still detected and works unchanged.
Saves stay separate either way.

## Linux build and launch

With both titles staged, use the default RexGlue 0.16.0 SDK.

```sh
python3 scripts/build_client.py --variants update
python3 scripts/run_linux.py --title-update usa
```

For GPU selection pass `--gpu.vulkan.device=1` at launch.

## Reproduce staging

`scripts/build_client.py --iso ... --title-update /path/to/title-update` runs
every step below. It is the same as the launcher's Build panel.

The old external `d3-patch` wrapper compared `digestSource` with the unrelated
`headerDigest` field. The correct comparison is SHA-1 of the base executable's
256-byte RSA signature. The fix is tracked in
[`patches/d3-patch-signature.patch`](../../../patches/d3-patch-signature.patch).
The corrected source is now in [`scripts/d3-patch`](../../../scripts/d3-patch).
`build_client.py` builds it against the XenonRecomp revision pinned in
`xenonrecomp.lock.json`, into `tools/d3-patch/`.
No mismatch override is used for update.

`scripts/extract_update.py` extracts the STFS package. It checks each block's
SHA-1 and writes `update-manifest.json`:

```sh
python3 scripts/extract_update.py /path/to/title-update /path/to/extracted-update
```

For another copy of the staged assets, choose a new output directory. Base
files are hardlinked when possible; replaced files are unlinked first, so the
base disc is never modified:

```sh
python3 scripts/stage_title_update.py \
  --base /path/to/base-disc \
  --update /path/to/extracted-update \
  --patcher /path/to/d3-patch \
  --output /path/to/new/updated-disc
```

The staging script checks the original executable, extraction manifest, every
update file, source identity/version/signature, and patched executable hash
before publishing the staged directory. Existing outputs are not overwritten.

## Address changes

[`relocations.json`](relocations.json) records the relocated function hints.
Code-context matching locates most entries; special cases are identified in
the record. All leaf hints have code-pointer references in the update read-only
data. This is static corroboration, not a runtime validation of every entry.
The update-specific leaf extent at `0x82517CA0` includes its shared return block
at `0x82517CB4`, resolving the analyzer's backward-branch validation failure.

The build verifies the source and patched executable hashes. The
[0.16 build client](../../../scripts/build_client.py) uses these hints for
both single-title and combined hosts on all platforms.
