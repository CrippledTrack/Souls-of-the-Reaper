# Shadow renderer: a Vulkan renderer (beta)

The Shadow renderer draws Diablo III with Vulkan instead of ReXGlue's emulated Xenos GPU,
in the style of Unleashed Recompiled's graphics layer. It hooks the game's Direct3D calls,
captures each frame's draws, and replays them through shaders converted by a fork of
[XenosRecomp](https://github.com/hedge-dev/XenosRecomp) (MIT). The name comes from its
first milestone, when it only ran in the shadow of ReXGlue's renderer, drawing the same
frames side by side.

## Using it

Shadow is an optional host on RexGlue 0.16.0. Build with
`python3 scripts/build_client.py --shadow` and select **Shadow** in the
launcher. For combined Base and Update, add `--native-variants --shared-guest`.
See [the build and launch guide](../../docs/building-the-game.md#experimental-shadow-renderer-on-linux)
for Vulkan requirements, comparison mode, and platform testing.

## Building the shader converter

Shadow uses the [XenosRecomp submodule](../../third_party/XenosRecomp).
A regular clone and the default RexGlue 0.16 Normal and Basic builds skip
the converter. The first `python3 scripts/build_client.py --shadow` initializes
the pinned revision and its nested dependencies, including prebuilt DXC.

[The shared patch helper](../../scripts/isolated_patches.py) copies the tracked
files to `port/out/xenosrecomp-patched/source` and applies
[the converter patches](../../patches/xenosrecomp) in filename order.
CMake builds in the sibling `build/` directory. No patches are applied to the
submodule. Keep `xenosrecomp.lock.json` in sync with the gitlink for source archives.
The build stamp tracks the revision, patch hashes and converter CMake options.

To build the converter alone, run the following from the repository root.
On Windows use a Visual Studio developer shell with LLVM's clang-cl available.

```sh
python3 scripts/build_client.py --task converter
python3 scripts/build_client.py --shadow --print-sdk-status
```

The status command never initializes the checkout. Use `--no-sdk-download`
on a game build to require an up-to-date converter and SDK. The Shadow build
stages the executable, DXC libraries and `shader_common.h` under
`game/bin/linux-x64/xenosrecomp/`. The platform-specific build scripts can
reuse an existing converter. The old `tools/XenosRecomp` checkout is unused.

## Status

[RENDERING.md](RENDERING.md) has the full design notes, milestone by milestone, including
the performance work and the debug options. In short:

- **Matches ReXGlue** on the title screen, main menu, inventory and early gameplay, except
  for edge aliasing: the game's 2x MSAA is drawn at 1x.
- **60 FPS in gameplay** in both modes. Capturing a frame costs about 4.5 ms on the game
  thread; static meshes are converted once and kept on the GPU.
- **Not done yet:** MSAA, stencil, a few alpha-test functions, stacked textures and 3D
  mipmaps and ultrawide beyond about 2.84:1. Dynamic
  resolution is a first version: it is driven by GPU time only, has been tried on the title
  screen and menus (not yet through gameplay), and a resolution change recreates the
  resolve images, which costs a moment each time.
- **Draw coverage:** the game has been seen drawing through two of its 14 Direct3D draw
  functions, both captured. The others log a warning the first time they are called.

## Background: getting the shaders

### What didn't work

My first attempt scanned memory at the title screen for container headers
(magic `0x102A11xx`). Those dumps were wrong. Diablo III never holds a complete container
in memory:

- **Header and microcode are stored apart.** The loader copies each header out of a resource
  record and the physical part (literal constants plus microcode) out of a separate stream,
  straight into GPU memory.
- **Vertex shaders are rewritten afterwards.** D3D patches them once per vertex layout, so
  the microcode the GPU receives doesn't match the original.

The bytes after each scanned header were unrelated data. The XenosRecomp numbers from that
first test (12% passing, crashes, out-of-memory errors) measured that junk, not XenosRecomp.

### Capture at creation

`port/src/experiments/shader_capture.cpp` fixes this. Its addresses come from
`guest_addresses.h` (the names here are the title update's). It hooks the
Direct3D in-place init functions that the game's loader (`sub_82585100` / `sub_82585280`)
calls with the D3D object and the GPU copy:

| Function | Shader | Header position in the object |
|---|---|---|
| `sub_82D692A0(object, physical)` | vertex | +872, after 832 bytes of per-layout patch tables |
| `sub_82D66188(object, physical)` | pixel | +40 |

Each hook saves the header followed by the physical part, which is the same layout as a
container on disk. It does this before the init runs, so vertex shaders are still
unpatched. The Shadow renderer uses these captures automatically; `--capture_shaders=<dir>`
also writes them to a folder of your choice.

The 2026-11-06 capture at the title screen:

- **1,437 unique shaders:** 650 vertex and 787 pixel, exactly the number of shader objects
  the game holds.
- **All 1,437 pass a control-flow sanity check** (`check_containers.py`).
- **Pixel shaders match the GPU byte for byte:** 110 of the 111 pixel shaders the GPU
  executed (ReXGlue's `--dump_shaders`) are identical to a capture (`match_ucode.py`).
  Vertex shaders differ, as expected, because the GPU only sees patched copies.
- **The whole set loads at startup.** Gameplay so far has not created any new shaders.

### XenosRecomp on the real shaders

| Step | Vertex | Pixel | Notes |
|---|---:|---:|---|
| Upstream `990d03b` | 438 / 650 | 545 / 787 | 983 of 1,437 (68%). No crashes or asserts. |
| + FOG interpolator | | | Diablo III passes fog in `FOG0`, missing from XenosRecomp's fixed list (454 shaders). |
| + pixel boolean constants | 650 / 650 | 787 / 787 | Pixel shaders address booleans as `b128`–`b255`; the constant table numbers them from 0 (12 shaders). |

Every shader compiles to DXIL and SPIR-V. Two control-flow fixes came from the main menu
(RENDERING.md, milestone 5): backward jumps are detected by target address rather than the
direction bit, which restores the per-light loop in 346 shaders, and `CondExecPred` blocks
are wrapped in their predicate check.

Other fork changes:
- `XenosRecomp --spirv <list> <out> <header>` converts to SPIR-V only; this is what the
  game runs on the player's machine.
- `XenosRecomp --batch <list> <out> <header>` also writes HLSL and DXIL (used by
  `run_batch.py`), and `--hlsl <in.hlsl> <out.spv> <ps|vs>` recompiles an edited HLSL file
  for shader debugging.
- `XENOSRECOMP_CF_COMMENTS=1` labels each control-flow instruction in the HLSL output.
- A failed assert throws instead of aborting, and an unknown vertex fetch reports its
  address.

## Tools in this folder

- `run_batch.py <XenosRecomp.exe> <shader_common.h> <capture dir> <out dir> [workers]`
  converts a capture folder by hand and summarises the results. Use the batch mode rather
  than one process per shader: launching thousands of copies of a freshly built, unsigned
  exe got it blocked by Windows Defender.
- `check_containers.py` and `match_ucode.py` validate captures.
- `gen_range_hooks.py` regenerates the Direct3D range hooks used by `--trace_draws`.

Captured shaders are game data and are not stored in the repository.
