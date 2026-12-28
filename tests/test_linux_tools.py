import argparse
import hashlib
import struct
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import import_ps3_save
import sdk_patches
import build_client
import codegen_title_update
import stage_title_update
from apply_generated_patches import patch_generated
from run_linux import launch_command, prepare_ps3_import
from stage_title_update import verify_patch_source


class LinuxToolsTests(unittest.TestCase):
    def test_explicit_window_mode_overrides_saved_preference(self):
        args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False, extra_features=True,
                                  game_dir=ROOT / "game", state_dir=pathlib.Path("/tmp/window-state"))
        for extra in (["--fullscreen=true"], ["--fullscreen", "false"]):
            command = launch_command(args, extra)
            self.assertIn("--pc_use_saved_window_mode=false", command)
            self.assertEqual(extra, command[-len(extra):])
        args.extra_features = False
        self.assertNotIn("--pc_use_saved_window_mode=false",
                         launch_command(args, ["--fullscreen=true"]))

    @unittest.skipUnless(shutil.which("clang++") or shutil.which("c++"), "C++ compiler required")
    def test_window_mode_persistence(self):
        harness = r"""
#include "features/pc_features_logic.h"
#include <cassert>
int main(int argc, char** argv) {
  assert(argc == 2);
  const auto path = std::filesystem::path(argv[1]) / "state/pc-settings.ini";
  using namespace d3::features;
  assert(ReadWindowMode(path, 2) == 2);
  for (int mode : {1, 2, 1}) {
    SaveWindowMode(path, mode);
    assert(ReadWindowMode(path, 0) == mode);
  }
  bool failed = false;
  try { SaveWindowMode(path, 3); }
  catch (const std::invalid_argument&) { failed = true; }
  assert(failed && ReadWindowMode(path, 0) == 1);
  for (const auto text : {"", "window_mode=0", "window_mode=3", "window_mode=-1",
                          "window_mode=2 garbage", "garbage"}) {
    std::ofstream(path) << text;
    assert(ReadWindowMode(path, 2) == 2);
  }
  // Both settings share the file and keep each other when saved.
  std::filesystem::remove(path);
  SaveRenderScale(path, 3);
  SaveWindowMode(path, 2);
  assert(ReadRenderScale(path, 0) == 3 && ReadWindowMode(path, 0) == 2);
  SaveRenderScale(path, 1);
  assert(ReadRenderScale(path, 0) == 1 && ReadWindowMode(path, 0) == 2);
  // Values from the earlier one-file-per-setting layout are still honoured.
  std::filesystem::remove(path);
  std::ofstream(path.parent_path() / "pc-render-scale.txt") << "2" << '\n';
  std::ofstream(path.parent_path() / "pc-window-mode.txt") << "1" << '\n';
  assert(ReadRenderScale(path, 0) == 2 && ReadWindowMode(path, 0) == 1);
  SaveWindowMode(path, 2);
  assert(ReadWindowMode(path, 0) == 2 && ReadRenderScale(path, 0) == 2);
  std::filesystem::remove(path.parent_path() / "pc-render-scale.txt");
  std::filesystem::remove(path.parent_path() / "pc-window-mode.txt");
  std::filesystem::remove(path);
  std::filesystem::create_directory(path);
  std::ofstream(path / "preserve") << "keep";
  failed = false;
  try { SaveWindowMode(path, 2); }
  catch (const std::exception&) { failed = true; }
  assert(failed && std::filesystem::exists(path / "preserve"));
  assert(!std::filesystem::exists(path.string() + ".tmp"));
}
"""
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source = root / "window-mode.cpp"
            source.write_text(harness)
            executable = root / "window-mode-test"
            compiler = shutil.which("clang++") or shutil.which("c++")
            subprocess.run([compiler, "-std=c++23", "-Wall", "-Wextra", "-Werror",
                            f"-I{ROOT / 'port/src'}", str(source),
                            str(ROOT / "port/src/features/pc_features_storage.cpp"),
                            "-o", str(executable)], check=True)
            subprocess.run([str(executable), str(root)], check=True)

    @unittest.skipUnless(shutil.which("clang++") or shutil.which("c++"), "C++ compiler required")
    def test_game_exit_runs_on_ui_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = pathlib.Path(directory) / "linux-exit-test"
            compiler = shutil.which("clang++") or shutil.which("c++")
            subprocess.run([compiler, "-std=c++23", "-Wall", "-Wextra", "-Werror",
                            f"-I{ROOT / 'tests/fixtures/exit'}",
                            str(ROOT / "tests/linux_exit.cpp"),
                            str(ROOT / "port/src/base_exit.cpp"),
                            str(ROOT / "port/src/title_update_exit.cpp"),
                            "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    @unittest.skipUnless(shutil.which("clang++") or shutil.which("c++"), "C++ compiler required")
    def test_shared_fullscreen_handler(self):
        source = (ROOT / "port/src/diablo3_app.h").read_text()
        start = source.index("  void OnKeyDown(")
        end = source.index("\n  }", start) + len("\n  }")
        handler = source[start:end].replace(" override", "")
        harness = r"""
#include <cassert>
namespace rex::ui {
enum class VirtualKey { kF11, kF4 };
struct KeyEvent {
  VirtualKey key;
  bool repeat = false, handled = false;
  VirtualKey virtual_key() const { return key; }
  bool prev_state() const { return repeat; }
  void set_handled(bool value) { handled = value; }
};
int dispatched = 0;
void ProcessKeyEvent(KeyEvent&) { ++dispatched; }
}
struct Window {
  bool fullscreen = false;
  int toggles = 0;
  bool IsFullscreen() const { return fullscreen; }
  void SetFullscreen(bool value) { fullscreen = value; ++toggles; }
};
struct App {
  Window win;
  Window* window() { return &win; }
HANDLER
};
int main() {
  App app;
  rex::ui::KeyEvent press{rex::ui::VirtualKey::kF11};
  app.OnKeyDown(press);
  assert(app.win.fullscreen && press.handled && app.win.toggles == 1);
  rex::ui::KeyEvent repeat{rex::ui::VirtualKey::kF11, true};
  app.OnKeyDown(repeat);
  assert(app.win.fullscreen && repeat.handled && app.win.toggles == 1);
  app.OnKeyDown(press);
  assert(!app.win.fullscreen && app.win.toggles == 2);
  rex::ui::KeyEvent other{rex::ui::VirtualKey::kF4};
  app.OnKeyDown(other);
  assert(!other.handled && rex::ui::dispatched == 1);
}
""".replace("HANDLER", handler)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "fullscreen.cpp").write_text(harness)
            compiler = shutil.which("clang++") or shutil.which("c++")
            for platform in ("linux", "windows"):
                executable = path / platform
                subprocess.run([compiler, "-std=c++23", "-Wall", "-Wextra", "-Werror",
                                "-D__linux__" if platform == "linux" else "-D_WIN32",
                                str(path / "fullscreen.cpp"), "-o", str(executable)], check=True)
                subprocess.run([str(executable)], check=True)

    def test_guest_patches_across_shards_and_repeat_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            for index, symbol in enumerate(("sub_831583B0", "sub_83158680", "sub_82632E00")):
                (root / f"diablo3_recomp.{index}.cpp").write_text(
                    f"DEFINE_REX_FUNC({symbol}) {{\n\t// original\n}}\n"
                    "DEFINE_REX_FUNC(sub_12345678) {\n\t// preserve\n}\n")
            caller = root / "diablo3_recomp.3.cpp"
            caller.write_text("DEFINE_REX_FUNC(sub_82DAD168) {\n\t// preserve\n\tsub_831583B0(ctx, base);\n}\n")
            patch_generated(root)
            first = {p: p.read_bytes() for p in root.iterdir()}
            patch_generated(root)
            self.assertEqual(first, {p: p.read_bytes() for p in root.iterdir()})
            for path in root.iterdir():
                self.assertIn("// preserve", path.read_text())
            self.assertIn("ppc_longjmp", (root / "diablo3_recomp.1.cpp").read_text())
            # The host setjmp runs in the caller, whose frame outlives the protected call.
            self.assertIn("\tD3_GUEST_SETJMP(ctx);\n", caller.read_text())
            self.assertTrue(caller.read_text().startswith('#include "guest_jump.h"\n'))

    def test_setjmp_without_callers_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            for index, symbol in enumerate(("sub_831583B0", "sub_83158680", "sub_82632E00")):
                (root / f"diablo3_recomp.{index}.cpp").write_text(f"DEFINE_REX_FUNC({symbol}) {{\n}}\n")
            before = {p: p.read_bytes() for p in root.iterdir()}
            with self.assertRaisesRegex(ValueError, "at least one call"):
                patch_generated(root)
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})

    def test_missing_symbol_does_not_partially_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            path = root / "diablo3_recomp.0.cpp"
            original = "DEFINE_REX_FUNC(sub_831583B0) {\n}\n"
            path.write_text(original)
            with self.assertRaises(ValueError):
                patch_generated(root)
            self.assertEqual(original, path.read_text())

    def test_duplicate_definition_does_not_patch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            path = root / "diablo3_recomp.0.cpp"
            original = "DEFINE_REX_FUNC(sub_831583B0) {\n}\n" * 2
            path.write_text(original)
            with self.assertRaises(ValueError):
                patch_generated(root)
            self.assertEqual(original, path.read_text())

    def test_launch_defaults_and_explicit_overrides(self):
        args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False,
                                  game_dir=pathlib.Path("/tmp/disc with spaces"),
                                  state_dir=pathlib.Path("/tmp/sotr-state"))
        command = launch_command(args, ["--render_target_path_vulkan=host",
                                        "--log_file", "/tmp/custom.log", "--vulkan_device=1"])
        self.assertIn("--game_data_root=/tmp/disc with spaces", command)
        self.assertNotIn("--render_target_path_vulkan=fsi", command)
        self.assertEqual(["--log_file"], [x for x in command if x.startswith("--log_file")])
        self.assertIn("--user_data_root=/tmp/sotr-state", command)

    def test_keyboard_enabled_and_can_be_disabled(self):
        args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False,
                                  game_dir=ROOT / "game", state_dir=ROOT / "state")
        self.assertIn("--mnk_mode=true", launch_command(args, []))
        for extra in (["--mnk_mode=false"], ["--mnk_mode", "false"]):
            command = launch_command(args, extra)
            self.assertNotIn("--mnk_mode=true", command)
            self.assertEqual(extra, command[-len(extra):])
        command = launch_command(args, ["--mnk_mouse=true", "--keybind_a=Return"])
        self.assertIn("--mnk_mouse=true", command)
        self.assertIn("--keybind_a=Return", command)

    def test_diagnostics_do_not_mount_game_or_saves(self):
        args = argparse.Namespace(probe=True, render_smoke=False)
        command = launch_command(args, [])
        self.assertEqual(1, len(command))
        self.assertTrue(command[0].endswith("d3-gpu-probe"))

    def test_user_data_override_keeps_default_cache_and_log_together(self):
        args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False,
                                  game_dir=ROOT / "game", state_dir=ROOT / "unused-state")
        command = launch_command(args, ["--user_data_root", "custom-state"])
        self.assertIn(f"--cache_root={ROOT / 'custom-state/cache'}", command)
        self.assertIn(f"--log_file={ROOT / 'custom-state/diablo3.log'}", command)


class TitleUpdateTests(unittest.TestCase):
    def inputs(self):
        base = bytearray(0x500)
        patch = bytearray(0x100)
        for data, option in ((base, 0x40006), (patch, 0x5FF)):
            data[:4] = b"XEX2"
            struct.pack_into(">I", data, 20, 1)
            struct.pack_into(">II", data, 24, option, 0x80)
        struct.pack_into(">I", base, 16, 0x100)
        struct.pack_into(">IIII", base, 0x80, 0x38E299CD, 2, 2, 0x394F07D4)
        base[0x108:0x208] = bytes(range(256))
        struct.pack_into(">III", patch, 0x80, 0x4C, 0x202, 2)
        patch[0x8C:0xA0] = hashlib.sha1(base[0x108:0x208]).digest()
        return base, patch

    def test_digest_uses_rsa_signature(self):
        base, patch = self.inputs()
        # The old checker used this unrelated security-header field.
        base[0x264:0x278] = b"\xEE" * 20
        verify_patch_source(base, patch)
        base[0x108] ^= 1
        with self.assertRaisesRegex(ValueError, "signature"):
            verify_patch_source(base, patch)

    def test_wrong_identity_and_versions_rejected(self):
        for offset in (0x80, 0x84, 0x8C):
            base, patch = self.inputs()
            struct.pack_into(">I", base, offset, 0)
            with self.assertRaisesRegex(ValueError, "versions"):
                verify_patch_source(base, patch)
        for offset in (0x84, 0x88):
            base, patch = self.inputs()
            struct.pack_into(">I", patch, offset, 6)
            with self.assertRaisesRegex(ValueError, "versions"):
                verify_patch_source(base, patch)

    def test_truncated_xex_rejected(self):
        base, patch = self.inputs()
        for broken_base, broken_patch in ((base[:12], patch), (base, patch[:48])):
            with self.assertRaises(ValueError):
                verify_patch_source(broken_base, broken_patch)

    def test_update_hooks_and_repeat_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            for index, symbol in enumerate(("sub_83161AD0", "sub_83161DA0", "sub_826374E8")):
                (root / f"diablo3_recomp.{index}.cpp").write_text(
                    f"DEFINE_REX_FUNC({symbol}) {{\n  // original\n}}\n")
            (root / "diablo3_recomp.3.cpp").write_text(
                "DEFINE_REX_FUNC(sub_82DAD168) {\n\tsub_83161AD0(ctx, base);\n}\n")
            patch_generated(root, "usa")
            first = {p: p.read_bytes() for p in root.iterdir()}
            patch_generated(root, "usa")
            self.assertEqual(first, {p: p.read_bytes() for p in root.iterdir()})
            text = "".join(p.read_text() for p in root.iterdir())
            self.assertIn("D3_GUEST_SETJMP(ctx);", text)
            self.assertNotIn("sub_83161AD0(ctx, base);", text)
            self.assertIn("ppc_longjmp", text)
            self.assertIn("D3RequestTitleUpdateExit();", text)
            self.assertNotIn("sub_831583B0", text)

    def test_update_extra_features_flag_and_plain_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            state = pathlib.Path(directory)
            (state / "pc-settings.ini").write_text("window_mode=1\nrender_scale=2\n")
            args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False, extra_features=True,
                                      title_update="usa", game_dir=pathlib.Path("/tmp/update-disc"),
                                      state_dir=state)
            command = launch_command(args, ["--vulkan_device=1"])
            self.assertTrue(command[0].endswith("linux-amd64-update-relwithdebinfo/diablo3"))
            self.assertIn("--extra_features=true", command)
            self.assertIn("--resolution_scale=2", command)
            self.assertIn("--update_data_root=/tmp/update-disc", command)
            self.assertIn("--vulkan_device=1", command)
            command = launch_command(args, ["--draw_resolution_scale_x=3"])
            self.assertNotIn("--resolution_scale=2", command)
            self.assertIn("--pc_use_saved_render_scale=false", command)
            args.extra_features = False
            command = launch_command(args, [])
            self.assertNotIn("--resolution_scale=2", command)
            self.assertNotIn("--extra_features=true", command)
            self.assertTrue(command[0].endswith("linux-amd64-update-relwithdebinfo/diablo3"))
            args.plain = True
            command = launch_command(args, [])
            self.assertTrue(command[0].endswith("linux-amd64-update-plain-relwithdebinfo/diablo3"))

    def test_update_never_patches_base_symbols(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            path = root / "diablo3_recomp.0.cpp"
            original = "DEFINE_REX_FUNC(sub_831583B0) {\n}\n"
            path.write_text(original)
            with self.assertRaises(ValueError):
                patch_generated(root, "usa")
            self.assertEqual(original, path.read_text())

    def test_shared_update_codegen_rejects_wrong_executable_before_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "Default.xex").write_bytes(b"wrong executable")
            with mock.patch.object(codegen_title_update.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "verified USA update"):
                    codegen_title_update.generate_update(root, "rexglue.exe")
                run.assert_not_called()

    def test_shared_update_codegen_checks_stamp_before_patching(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            game = root / "game"
            game.mkdir()
            data = b"test executable"
            (game / "Default.xex").write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            generated = root / "port/generated/update"
            generated.mkdir(parents=True)
            config = root / "port/title_updates/update/config"
            config.mkdir(parents=True)
            (config.parent / "diablo3_manifest.toml").write_text("manifest")
            (config / "hints.toml").write_text("one")
            with mock.patch.object(codegen_title_update, "ROOT", root), mock.patch.object(codegen_title_update, "USA_UPDATE_SHA256", digest), mock.patch.object(codegen_title_update, "patch_generated") as patch:
                with self.assertRaisesRegex(ValueError, "missing or stale"):
                    codegen_title_update.generate_update(game, "rexglue.exe", True)
                patch.assert_not_called()
                # A stamp from before the inputs were recorded (only the executable hash) is stale.
                (generated / codegen_title_update.STAMP).write_text(digest)
                with self.assertRaisesRegex(ValueError, "missing or stale"):
                    codegen_title_update.generate_update(game, "rexglue.exe", True)
                (generated / codegen_title_update.STAMP).write_text(
                    codegen_title_update.json.dumps(codegen_title_update.codegen_inputs("update")))
                self.assertEqual(codegen_title_update.generate_update(game, "rexglue.exe", True), generated)
                patch.assert_called_once_with(generated, "usa")
                # Editing a function hint makes the generated sources stale (M2).
                (config / "hints.toml").write_text("two")
                self.assertFalse(codegen_title_update.stamp_current("update"))
                (config / "hints.toml").write_text("one")
                self.assertTrue(codegen_title_update.stamp_current("update"))
                with mock.patch.object(codegen_title_update.sdk_patches, "lock",
                                       return_value={"commit": "0" * 40}):
                    self.assertFalse(codegen_title_update.stamp_current("update"))

    def test_cmake_checks_the_stamp_codegen_writes(self):
        # port/title_updates/rexglue.cmake refuses to configure unless the stamp names the
        # verified executable; it must read the file and field that generate() writes.
        cmake = (ROOT / "port/title_updates/rexglue.cmake").read_text()
        self.assertIn(f'"${{_generated}}/{codegen_title_update.STAMP}"', cmake)
        self.assertIn('GET "${_update_stamp_json}" executable)', cmake)
        self.assertIn("executable", codegen_title_update.codegen_inputs("update"))
        self.assertIn(f'"{codegen_title_update.USA_UPDATE_SHA256}"', cmake)

    def test_failed_update_regeneration_invalidates_existing_stamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            game = root / "game"
            game.mkdir()
            data = b"test executable"
            (game / "Default.xex").write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            generated = root / "port/generated/update"
            generated.mkdir(parents=True)
            stamp = generated / codegen_title_update.STAMP
            stamp.write_text(digest)
            manifest = root / "port/title_updates/update"
            manifest.mkdir(parents=True)
            (manifest / "diablo3_manifest.toml").write_text('game_root = "../../../game-update"')
            with mock.patch.object(codegen_title_update, "ROOT", root), mock.patch.object(codegen_title_update, "USA_UPDATE_SHA256", digest), mock.patch.object(codegen_title_update.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "rexglue")), mock.patch.object(codegen_title_update, "patch_generated") as patch:
                with self.assertRaises(subprocess.CalledProcessError):
                    codegen_title_update.generate_update(game, "rexglue.exe")
                self.assertFalse(stamp.exists())
                patch.assert_not_called()

    def test_update_launch_selects_separate_binary(self):
        args = argparse.Namespace(legacy_sdk=True, probe=False, render_smoke=False, extra_features=False,
                                  title_update="usa", game_dir=pathlib.Path("/tmp/update-disc"),
                                  state_dir=pathlib.Path("/tmp/update-state"))
        command = launch_command(args, [])
        self.assertTrue(command[0].endswith("linux-amd64-update-relwithdebinfo/diablo3"))
        self.assertIn("--game_data_root=/tmp/update-disc", command)
        self.assertIn("--user_data_root=/tmp/update-state", command)
        self.assertIn("--update_data_root=/tmp/update-disc", command)




class Ps3SaveImportTests(unittest.TestCase):
    @staticmethod
    def varint(value):
        result = bytearray()
        while value > 127:
            result.append((value & 127) | 128)
            value >>= 7
        result.append(value)
        return bytes(result)

    @classmethod
    def integer(cls, number, value):
        return cls.varint(number << 3) + cls.varint(value)

    @classmethod
    def message(cls, number, value):
        return cls.varint((number << 3) | 2) + cls.varint(len(value)) + value

    @staticmethod
    def encrypt(data):
        state = 0x305F92D82EC9A01B
        result = bytearray()
        for plain in data:
            result.append(plain ^ (state & 255))
            state = (((state ^ plain) << 56) | (state >> 8)) & 0xFFFFFFFFFFFFFFFF
        return bytes(result)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = pathlib.Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        entity = self.integer(1, 123) + self.integer(2, 0xDA93EB8A4006B788)
        digest = self.integer(1, 905) + self.message(2, entity)
        hero = (self.integer(1, 905) + self.message(2, digest) +
                self.message(3, self.integer(1, 1)) + self.message(123, b"unknown field"))
        account = self.integer(1, 108) + self.message(2, self.integer(1, 1))
        profile = self.message(1, self.integer(1, 1))
        index = self.message(1, self.message(1, entity))
        for name, data in {"ACCOUNT.DAT": account, "PROFILE.DAT": profile,
                           "HEROES.IDX": index, "4006B788.HRO": hero}.items():
            (self.source / name).write_bytes(self.encrypt(data))
        (self.source / "PREFS.DAT").write_bytes(b"platform preferences")
        self.before = {p.name: p.read_bytes() for p in self.source.iterdir()}

    def test_import_preserves_payloads_and_source(self):
        output = self.root / "new-state"
        report = import_ps3_save.import_save(self.source, output, import_ps3_save.DEFAULT_XUID)
        package = pathlib.Path(report["destination_package"])
        self.assertEqual(self.before["ACCOUNT.DAT"], (package / "account.dat").read_bytes())
        self.assertEqual(self.before["4006B788.HRO"],
                         (package / "heroes/da93eb8a4006b788.dat").read_bytes())
        self.assertFalse((package / "prefs.dat").exists())
        self.assertTrue((output / "import-report.json").is_file())
        self.assertFalse(report["runtime_validated"])
        self.assertEqual(self.before, {p.name: p.read_bytes() for p in self.source.iterdir()})
        # Compare against the output as an Xbox reference on a second inspection.
        _, compared, _ = import_ps3_save.inspect_source(self.source, package)
        self.assertTrue(compared["known_update_versions_match"])

    def test_launch_imports_once_and_preserves_subsequent_saves(self):
        output = self.root / "launch-state"
        self.assertEqual(prepare_ps3_import(self.source, output), "Imported PS3 save")
        account = output / import_ps3_save.DEFAULT_XUID / "394F07D4/00000001/d3save/account.dat"
        account.write_bytes(b"subsequent game save")
        self.assertEqual(prepare_ps3_import(self.source, output), "Reusing imported PS3 save")
        self.assertEqual(account.read_bytes(), b"subsequent game save")
        with self.assertRaises(import_ps3_save.SaveError):
            prepare_ps3_import(self.root / "different-source", output)
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        with self.assertRaises(import_ps3_save.SaveError):
            prepare_ps3_import(self.source, unrelated)

    def test_existing_output_is_never_overwritten(self):
        output = self.root / "existing"
        output.mkdir()
        (output / "keep").write_bytes(b"existing save")
        with self.assertRaises(FileExistsError):
            import_ps3_save.import_save(self.source, output, import_ps3_save.DEFAULT_XUID)
        self.assertEqual((output / "keep").read_bytes(), b"existing save")

    def test_output_cannot_overlap_source(self):
        for output in (self.source, self.source / "new", self.root):
            with self.subTest(output=output), self.assertRaises(import_ps3_save.SaveError):
                import_ps3_save.import_save(self.source, output, import_ps3_save.DEFAULT_XUID)
        self.assertEqual(self.before, {p.name: p.read_bytes() for p in self.source.iterdir()})

    def test_index_mismatch_rejects_import(self):
        (self.source / "HEROES.IDX").write_bytes(self.encrypt(
            self.message(1, self.message(1, self.integer(1, 123) + self.integer(2, 456)))))
        with self.assertRaises(import_ps3_save.SaveError):
            import_ps3_save.import_save(self.source, self.root / "output", import_ps3_save.DEFAULT_XUID)
        self.assertFalse((self.root / "output").exists())

    def test_unknown_version_inspects_but_does_not_import(self):
        account = self.integer(1, 109) + self.message(2, self.integer(1, 1))
        (self.source / "ACCOUNT.DAT").write_bytes(self.encrypt(account))
        _, report, _ = import_ps3_save.inspect_source(self.source)
        self.assertFalse(report["known_update_versions_match"])
        with self.assertRaises(import_ps3_save.SaveError):
            import_ps3_save.import_save(self.source, self.root / "output", import_ps3_save.DEFAULT_XUID)

    def test_corrupt_wire_data_and_symlinks_are_rejected(self):
        for data in (b"", b"\x08\x80", b"\x12\xff\x7f", b"\x00", b"\x0f"):
            with self.subTest(data=data), self.assertRaises(import_ps3_save.SaveError):
                import_ps3_save.fields(data)
        (self.source / "4006B788.HRO").unlink()
        external = self.root / "external"
        external.write_bytes(self.before["4006B788.HRO"])
        (self.source / "4006B788.HRO").symlink_to(external)
        with self.assertRaises(import_ps3_save.SaveError):
            import_ps3_save.inspect_source(self.source)


class BuildClientTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)

    def args(self, **overrides):
        values = dict(legacy_sdk=True, iso=None, title_update=None, variants=["base"], data_only=False,
                      game_dir=self.root / "game", game_dir_update=self.root / "game-update",
                      sdk_source=self.root / "sdk", sdk_prefix=self.root / "prefix", patcher=None,
                      cmake="cmake", jobs=2, regenerate=False, no_sdk_download=False, basic=False)
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_staging_never_writes_through_hardlinks_to_the_base_disc(self):
        base, update, output = self.root / "base", self.root / "update", self.root / "out/update"
        (base / "CPKs").mkdir(parents=True)
        (base / "Default.xex").write_bytes(b"base")
        (base / "CPKs/Common.cpk").write_bytes(b"common")
        files = []
        for name in ("Default.xexp", "CPKs/Patch.cpk", "CPKs/Patch2.cpk",
                     "CPKs/enUS_Patch.cpk", "CPKs/enUS_Patch2.cpk"):
            (update / name).parent.mkdir(parents=True, exist_ok=True)
            (update / name).write_bytes(name.encode())
            files.append(dict(path=name, size=len(name), sha256=hashlib.sha256(name.encode()).hexdigest()))
        (update / "update-manifest.json").write_text(build_client.json.dumps(dict(
            sha256="pkg", title_id="394F07D4", media_id="38E299CD", version=2,
            block_hashes_verified=True, files=files)))
        patcher = self.root / "patch.sh"
        patcher.write_text('#!/bin/sh\nprintf patched > "$3"\n')
        patcher.chmod(0o755)
        sha = lambda data: hashlib.sha256(data).hexdigest()
        with mock.patch.multiple(stage_title_update, DISC_SHA256=sha(b"base"), USA_UPDATE_SHA256=sha(b"patched"),
                                 USA_UPDATE_PACKAGE_SHA256="pkg", verify_patch_source=mock.DEFAULT):
            (base / "bin").mkdir()
            (base / "bin/diablo3").touch()
            stage_title_update.stage(base, update, output, patcher)
        self.assertFalse((output / "bin").exists())
        self.assertEqual((base / "Default.xex").read_bytes(), b"base")
        self.assertEqual((output / "Default.xex").read_bytes(), b"patched")
        self.assertEqual((output / "CPKs/Patch.cpk").read_bytes(), b"CPKs/Patch.cpk")
        self.assertFalse((base / "CPKs/Patch.cpk").exists())
        self.assertTrue((output / "CPKs/Common.cpk").samefile(base / "CPKs/Common.cpk"))

    def test_wrong_disc_is_rejected_before_extracting(self):
        iso = self.root / "other.iso"
        iso.write_bytes(b"x")
        with mock.patch.object(build_client.extract_disc, "file_sha256", return_value="0" * 64), \
                mock.patch.object(build_client.extract_disc, "extract") as extract:
            with self.assertRaisesRegex(build_client.BuildError, "not the USA"):
                build_client.plan(self.args(iso=iso, data_only=True))
            extract.assert_not_called()
        with self.assertRaisesRegex(build_client.BuildError, "choose your disc image"):
            build_client.plan(self.args(data_only=True))

    def test_incomplete_update_folder_is_never_replaced(self):
        (self.root / "game-update").mkdir()
        with mock.patch.object(build_client, "base_ready", return_value=True):
            with self.assertRaisesRegex(build_client.BuildError, "move it aside"):
                build_client.plan(self.args(variants=["update"], title_update=self.root / "tu"))
            (self.root / "game-update").rmdir()
            with self.assertRaisesRegex(build_client.BuildError, "Title Update package"):
                build_client.plan(self.args(variants=["update"]))

    def test_finished_steps_are_skipped_and_codegen_is_reused(self):
        (self.root / "game").mkdir()
        (self.root / "prefix/bin").mkdir(parents=True)
        (self.root / "prefix/bin/rexglue").touch()
        args = self.args(variants=["base", "update-plain"])
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, update_ready=mock.DEFAULT,
                                 missing_tools=mock.DEFAULT, converter_state=mock.DEFAULT) as mocks:
            mocks["base_ready"].return_value = mocks["update_ready"].return_value = True
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = "current"
            steps = build_client.plan(args)
        self.assertEqual([title for title, _ in steps],
                         ["Build Base (codegen and compile)", "Build Update (no extras) (codegen and compile)"])
        for regenerate, stamped in ((False, True), (True, True), (False, False)):
            args.regenerate = regenerate
            with mock.patch.object(build_client.codegen_title_update, "stamp_current", return_value=stamped), \
                    mock.patch.object(build_client, "run") as run:
                build_client.build_variant(args, "update-plain")
            command = [str(arg) for arg in run.call_args.args]
            self.assertIn("--no-extra-features", command)
            if not build_client.WINDOWS and not build_client.MACOS:
                self.assertIn("--legacy-sdk", command)
            self.assertEqual(command[command.index("--title-update") + 1], "usa")
            self.assertEqual("--skip-codegen" in command, stamped and not regenerate)

    def test_macos_builds_with_build_macos_into_the_arch_folder(self):
        args = self.args()
        with mock.patch.multiple(build_client, WINDOWS=False, MACOS=True, MACOS_ARCH="arm64",
                                 BUILD_PREFIX="macos-arm64"), \
                mock.patch.object(build_client.codegen_title_update, "stamp_current", return_value=False), \
                mock.patch.object(build_client, "run") as run:
            build_client.build_variant(args, "update")
            folder = build_client.variant_build_dir(args, "update")
            paths = build_client.legacy_sdk_paths(build_client.build_profiles.get(None))
        command = [str(arg) for arg in run.call_args.args]
        self.assertTrue(command[1].endswith("build_macos.py"))
        self.assertEqual(command[command.index("--arch") + 1], "arm64")
        self.assertEqual(command[command.index("--cmake") + 1], "cmake")
        self.assertNotIn("--sdk-source", command)
        self.assertEqual(folder.name, "macos-arm64-update-relwithdebinfo")
        self.assertEqual(paths[1].name, "rexglue-install-macos")
        with mock.patch.multiple(build_client, MACOS=True, MACOS_ARCH="x86_64"):
            self.assertEqual(build_client.legacy_sdk_paths(build_client.build_profiles.get(None))[1].name,
                             "rexglue-install-macos-x86_64")


class ShaderConverterTests(BuildClientTests):
    """Legacy Normal builds include Shadow; its shader converter (XenosRecomp) is a
    pinned component built once before the game, like the SDK."""

    def plan(self, state="current", sdk=True, **overrides):
        args = self.args(**overrides)
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, sdk_installed=mock.DEFAULT,
                                 missing_tools=mock.DEFAULT, check_free_space=mock.DEFAULT,
                                 converter_state=mock.DEFAULT) as mocks:
            mocks["base_ready"].return_value = True
            mocks["sdk_installed"].return_value = sdk
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = state
            return args, [title for title, _ in build_client.plan(args)]

    def test_the_converter_is_built_once_after_the_sdk_and_before_the_game(self):
        step = "Build shader converter (one-time)"
        _, steps = self.plan("missing", sdk=False)
        self.assertEqual(steps, ["Build ReXGlue SDK (one-time)", step, "Build Base (codegen and compile)"])
        _, steps = self.plan("stale")
        self.assertEqual(steps, [step, "Build Base (codegen and compile)"])
        _, steps = self.plan("current")
        self.assertEqual(steps, ["Build Base (codegen and compile)"])
        _, steps = self.plan("missing", data_only=True)
        self.assertEqual(steps, [], "preparing game folders needs no converter")

    def test_the_converter_download_needs_the_same_approval_as_the_sdk(self):
        with self.assertRaisesRegex(build_client.BuildError, "XenosRecomp.*not approved"):
            self.plan("missing", no_sdk_download=True)
        with self.assertRaisesRegex(build_client.BuildError, "out of date.*not approved"):
            self.plan("stale", no_sdk_download=True)
        self.plan("current", no_sdk_download=True)  # nothing to download

    def test_every_build_gets_the_converter_beside_it(self):
        converter = build_client.shader_converter
        args = self.args()
        build = build_client.variant_build_dir(args, "base")
        with mock.patch.object(build_client, "build_variant") as compile_, \
                mock.patch.object(converter, "state", return_value="current"), \
                mock.patch.object(converter, "staged", return_value=False), \
                mock.patch.object(converter, "stage") as stage, \
                mock.patch.object(pathlib.Path, "is_dir", return_value=True), \
                mock.patch("builtins.print"):
            build_client.build_and_stage(args, "base")
        compile_.assert_called_once_with(args, "base", None)
        stage.assert_called_once_with(build)
        with mock.patch.object(build_client, "build_variant"), \
                mock.patch.object(converter, "state", return_value="current"), \
                mock.patch.object(converter, "staged", return_value=True), \
                mock.patch.object(converter, "stage") as stage, \
                mock.patch.object(pathlib.Path, "is_dir", return_value=True):
            build_client.build_and_stage(args, "base")
        stage.assert_not_called()

    def test_normal_builds_use_the_plain_folder_names(self):
        profiles = build_client.build_profiles
        normal = profiles.get(None)
        self.assertEqual(list(profiles.PROFILES), ["normal"])
        self.assertEqual(normal.build_name("linux-amd64", True, False), "linux-amd64-update-relwithdebinfo")
        self.assertEqual(normal.cmake_options, ())
        own = profiles.Profile(id="lab", label="Lab", suffix="-lab", sdk_patch_dir="lab")
        self.assertEqual(own.build_name("win-amd64", True, True), "win-amd64-update-plain-lab-relwithdebinfo")
        self.assertEqual(own.sdk_paths("linux")[1].name, "rexglue-install-linux-lab")

    def test_a_missing_profile_tool_stops_only_that_profile(self):
        profiles = build_client.build_profiles
        lab = profiles.Profile(id="lab", label="Lab", tools={
            build_client.platform.system(): (profiles.Tool("no-such-tool-xyz", "Lab tool"),)})
        with mock.patch.dict(profiles.PROFILES, {"lab": lab}):
            with self.assertRaisesRegex(build_client.BuildError, "Lab tool was not found"):
                self.plan(profile="lab")
            self.plan(profile="normal")  # unaffected

    def test_status_reports_the_converter(self):
        with mock.patch.object(build_client, "converter_state", return_value="stale"), \
                mock.patch.object(build_client, "sdk_state", return_value="current"), \
                mock.patch("builtins.print") as printed, \
                mock.patch("sys.argv", ["build_client.py", "--legacy-sdk", "--print-sdk-status"]):
            build_client.main()
        status = build_client.json.loads(printed.call_args.args[0])
        self.assertEqual(status["converter"]["state"], "stale")
        self.assertEqual(status["converter"]["commit"], build_client.shader_converter.lock()["commit"])
        self.assertIn("hedge-dev/XenosRecomp", status["converter"]["repository"])

    def test_converter_state_follows_the_pinned_commit_and_patch(self):
        converter = build_client.shader_converter
        source = self.root / "XenosRecomp"
        self.assertEqual(converter.state(source), "missing")
        for path in converter.files(source):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        self.assertEqual(converter.state(source), "stale")
        (source / "build" / converter.STAMP).write_text(build_client.json.dumps(converter._wanted()))
        self.assertEqual(converter.state(source), "current")
        with mock.patch.object(converter, "PATCH_DIR", self.root):
            self.assertEqual(converter.state(source), "stale")
            (self.root / "01.patch").write_text("first")
            (source / "build" / converter.STAMP).write_text(build_client.json.dumps(converter._wanted()))
            self.assertEqual(converter.state(source), "current")
            (self.root / "01.patch").write_text("second")
            self.assertEqual(converter.state(source), "stale")
        game = self.root / "game-build"
        self.assertFalse(converter.staged(game, source))
        converter.stage(game, source)
        self.assertTrue(converter.staged(game, source))
        self.assertTrue((game / "xenosrecomp" / converter.EXECUTABLE).is_file())


class BasicModeTests(ShaderConverterTests):
    """Executables without a verified PC-features and Shadow port build basic: plain, with no
    Shadow renderer (title_updates.EXECUTABLES); --basic asks for that for any executable."""

    def basic(self, *variants, basic=False, verified=None):
        args = self.args(variants=list(variants), basic=basic)
        table = {sha: dict(entry, verified=set(entry["verified"]))
                 for sha, entry in build_client.title_updates_module.EXECUTABLES.items()}
        for sha, checked in (verified or {}).items():
            table[sha]["verified"] = checked
        with mock.patch.dict(build_client.title_updates_module.EXECUTABLES, table):
            notices = build_client.basic_variants(args)
        return args, notices

    def test_verified_executables_build_as_asked(self):
        args, notices = self.basic("base", "update-plain")
        self.assertEqual((args.variants, args.basic_variants, notices), (["base", "update-plain"], set(), []))

    def test_basic_builds_are_plain_and_without_the_shadow_renderer(self):
        args, notices = self.basic("base", "base-plain", "update", basic=True)
        self.assertEqual(args.variants, ["base-plain", "update-plain"])
        self.assertEqual(args.basic_variants, {"base-plain", "update-plain"})
        self.assertEqual(len(notices), 2)
        # An executable whose Shadow port is unverified is basic without asking.
        args, _ = self.basic("base", "update", verified={build_client.USA_UPDATE_SHA256: {"extras"}})
        self.assertEqual((args.variants, args.basic_variants), (["base", "update-plain"], {"update-plain"}))

    def test_basic_builds_need_no_converter_and_drop_a_staged_one(self):
        args = self.args(variants=["base-plain"], basic=True)
        args.basic_variants = {"base-plain"}
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, sdk_installed=mock.DEFAULT,
                                 missing_tools=mock.DEFAULT, check_free_space=mock.DEFAULT,
                                 converter_state=mock.DEFAULT) as mocks:
            mocks["base_ready"].return_value = mocks["sdk_installed"].return_value = True
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = "missing"
            steps = [title for title, _ in build_client.plan(args)]
        self.assertEqual(steps, ["Build Base (basic) (codegen and compile)"])
        with mock.patch.object(build_client.codegen_title_update, "stamp_current", return_value=False), \
                mock.patch.object(build_client, "run") as run:
            build_client.build_variant(args, "base-plain")
        self.assertIn("--basic", [str(a) for a in run.call_args.args])
        build = build_client.variant_build_dir(args, "base-plain")
        with mock.patch.object(build_client, "build_variant"), \
                mock.patch.object(build_client.shader_converter, "stage") as stage, \
                mock.patch.object(pathlib.Path, "is_dir", return_value=True), \
                mock.patch.object(build_client.shutil, "rmtree") as rmtree:
            build_client.build_and_stage(args, "base-plain")
        rmtree.assert_called_once_with(build / "xenosrecomp")
        stage.assert_not_called()


class SdkStampTests(unittest.TestCase):
    def test_stamp_is_current_only_for_the_pinned_commit_and_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp)
            self.assertEqual(sdk_patches.stamp_state(prefix, "linux"), "stale")  # no stamp
            sdk_patches.write_stamp(prefix, "linux")
            self.assertEqual(sdk_patches.stamp_state(prefix, "linux"), "current")
            self.assertEqual(sdk_patches.stamp_state(prefix, "win"), "stale")  # other host's patch set
            stamp = prefix / sdk_patches.STAMP
            stamp.write_text(stamp.read_text().replace(sdk_patches.lock()["commit"], "0" * 40))
            self.assertEqual(sdk_patches.stamp_state(prefix, "linux"), "stale")

    def test_an_sdk_built_for_another_cpu_target_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp)
            sdk_patches.write_stamp(prefix, "macos", target="-march=armv8-a")
            self.assertEqual(sdk_patches.stamp_state(prefix, "macos", target="-mcpu=apple-m1"), "stale")
            sdk_patches.write_stamp(prefix, "macos", target="-mcpu=apple-m1")
            self.assertEqual(sdk_patches.stamp_state(prefix, "macos", target="-mcpu=apple-m1"), "current")
            # Hosts that record no target keep their stamps as before.
            sdk_patches.write_stamp(prefix, "linux")
            self.assertNotIn("target", sdk_patches.json.loads((prefix / sdk_patches.STAMP).read_text()))

    def test_patch_hash_changes_with_patch_contents(self):
        before = sdk_patches.patch_hash("linux")
        with mock.patch.object(sdk_patches, "ROOT", pathlib.Path(tempfile.mkdtemp())) as root:
            for name in sdk_patches.PATCH_DIRS["linux"]:
                (root / "patches" / name).mkdir(parents=True)
            (root / "patches/common/a.patch").write_bytes(b"one\r\n")
            first = sdk_patches.patch_hash("linux")
            (root / "patches/common/a.patch").write_bytes(b"one\n")
            self.assertEqual(first, sdk_patches.patch_hash("linux"))  # line endings ignored
            (root / "patches/common/a.patch").write_bytes(b"two\n")
            self.assertNotEqual(first, sdk_patches.patch_hash("linux"))
        self.assertEqual(before, sdk_patches.patch_hash("linux"))

    def test_codegen_patch_hash_covers_only_code_generator_sections(self):
        with mock.patch.object(sdk_patches, "ROOT", pathlib.Path(tempfile.mkdtemp())) as root:
            self.addCleanup(shutil.rmtree, root, True)
            patch = root / "patches/common/a.patch"
            patch.parent.mkdir(parents=True)
            runtime = "--- a/src/kernel/x.cpp\n+++ b/src/kernel/x.cpp\n@@ -1 +1 @@\n-a\n+b\n"
            codegen = "--- a/src/codegen/y.cpp\n+++ b/src/codegen/y.cpp\n@@ -1 +1 @@\n-c\n+d\n"
            patch.write_text(runtime + codegen)
            first = sdk_patches.codegen_patch_hash()
            patch.write_text(runtime.replace("+b", "+B") + codegen)
            self.assertEqual(first, sdk_patches.codegen_patch_hash())
            patch.write_text(runtime + codegen.replace("+d", "+D"))
            self.assertNotEqual(first, sdk_patches.codegen_patch_hash())


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
                           "-c", "core.autocrlf=false", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git required")
class SdkCheckoutTests(unittest.TestCase):
    """H1/H2: a failed, cancelled or outdated SDK build must never block the next one."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        self.upstream = self.root / "upstream"
        self.upstream.mkdir()
        git("init", "-q", cwd=self.upstream)
        self.source = self.upstream / "profile.cpp"
        self.source.write_bytes(b"one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
        git("add", ".", cwd=self.upstream)
        git("commit", "-qm", "first", cwd=self.upstream)
        self.first = git("rev-parse", "HEAD", cwd=self.upstream)
        # Like rexglue-username.patch and rexglue-systemlink-net.patch: the second patch
        # rewrites lines the first one needs as context, so "already applied" can't be detected.
        self.patches = []
        for old, new in ((b"three\n", b"THREE\n"), (b"two\n", b"TWO\n")):
            text = self.source.read_bytes()
            self.source.write_bytes(text.replace(old, new))
            self.patches.append(self.root / f"{len(self.patches)}.patch")
            self.patches[-1].write_bytes((git("diff", cwd=self.upstream) + "\n").encode())
            git("commit", "-qam", "patch", cwd=self.upstream)
        git("reset", "-q", "--hard", self.first, cwd=self.upstream)
        self.sdk = self.root / "tools/sdk"
        self.commands = []

    def run_command(self, *args):
        self.commands.append([str(arg) for arg in args])
        subprocess.run([str(arg) for arg in args], check=True, capture_output=True)

    def build(self, commit):
        with mock.patch.object(sdk_patches, "lock", return_value={"repository": str(self.upstream),
                                                                    "commit": commit}):
            sdk_patches.checkout_pinned_sdk(self.sdk, self.run_command, config=("core.autocrlf=false",))
        for patch in self.patches:
            sdk_patches.apply_patch(self.sdk, patch)

    def test_rebuild_after_failure_reapplies_patches(self):
        self.build(self.first)
        (self.sdk / "out").mkdir()  # ignored build output survives
        (self.sdk / ".gitignore").write_text("out/\n")
        (self.sdk / "added.cpp").write_text("copied source")
        (self.sdk / "out/object.o").write_text("built")
        self.build(self.first)  # the compile failed or was cancelled; run again
        self.assertEqual((self.sdk / "profile.cpp").read_bytes(),
                         b"one\nTWO\nTHREE\nfour\nfive\nsix\nseven\n")
        self.assertFalse((self.sdk / "added.cpp").exists())
        self.assertTrue((self.sdk / "out/object.o").exists())

    def test_new_pin_is_fetched_into_an_existing_checkout(self):
        self.build(self.first)
        (self.upstream / "new.txt").write_text("new")
        git("add", ".", cwd=self.upstream)
        git("commit", "-qm", "second", cwd=self.upstream)
        second = git("rev-parse", "HEAD", cwd=self.upstream)
        self.build(second)
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.sdk), second)
        self.assertTrue((self.sdk / "new.txt").exists())

    def test_interrupted_clone_is_discarded(self):
        partial = self.sdk.with_name("sdk.partial")
        (partial / ".git").mkdir(parents=True)
        (partial / ".git/HEAD").write_text("half a clone")
        self.build(self.first)
        self.assertFalse(partial.exists())
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.sdk), self.first)

    def test_unrelated_folder_is_not_replaced(self):
        self.sdk.mkdir(parents=True)
        (self.sdk / "notes.txt").write_text("mine")
        with self.assertRaisesRegex(ValueError, "not a git checkout"):
            self.build(self.first)
        self.assertEqual((self.sdk / "notes.txt").read_text(), "mine")


def fake_disc(path, files):
    """Write a minimal XDVDFS image whose root holds `files` ({name: bytes})."""
    sector, image = 34, bytearray(34 * 2048)
    image[32 * 2048:32 * 2048 + 20] = b"MICROSOFT*XBOX*MEDIA"
    table, entries = bytearray(), []
    for name, data in files.items():
        entries.append((name.encode(), sector, data))
        sector += max(1, -(-len(data) // 2048))
    offsets = []
    for index, (name, _, _) in enumerate(entries):
        offsets.append(len(table))
        table += bytes(14 + len(name))
        table += bytes(-len(table) % 4)
    for index, (name, start, data) in enumerate(entries):
        right = offsets[index + 1] // 4 if index + 1 < len(entries) else 0
        struct.pack_into("<HHIIBB", table, offsets[index], 0, right, start, len(data), 0, len(name))
        table[offsets[index] + 14:offsets[index] + 14 + len(name)] = name
    table += bytes(-len(table) % 2048)
    struct.pack_into("<II", image, 32 * 2048 + 20, 33, len(table))
    image[33 * 2048:33 * 2048 + len(table)] = table[:2048]
    for _, start, data in entries:
        image += bytes(start * 2048 - len(image))
        image += data + bytes(-len(data) % 2048)
    path.write_bytes(bytes(image))


class ExtractionTests(unittest.TestCase):
    """H3 and M4: interrupted extractions resume; unsafe names never leave the folder."""

    def setUp(self):
        import extract_disc
        self.extract_disc = extract_disc
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        self.files = {"Default.xex": bytes(range(256)) * 40, "small.bin": b"tiny"}
        self.iso = self.root / "disc.iso"
        fake_disc(self.iso, self.files)

    def test_killed_extraction_resumes(self):
        game = self.root / "game"
        original = self.extract_disc.Disc.chunks

        def killed(disc, sector, length):
            for count, data in enumerate(original(disc, sector, length)):
                if count == 2:
                    raise KeyboardInterrupt  # stands in for taskkill /F or SIGTERM
                yield data

        with mock.patch.object(self.extract_disc, "CHUNK", 1024), \
                mock.patch.object(self.extract_disc.Disc, "chunks", killed):
            with self.assertRaises(KeyboardInterrupt):
                self.extract_disc.extract(self.iso, game)
        self.assertFalse((game / "Default.xex").exists())  # no truncated file under the real name
        self.assertEqual((game / "Default.xex.part").stat().st_size, 2048)
        self.assertEqual(self.extract_disc.bytes_to_extract(self.iso, game),
                         sum(map(len, self.files.values())) - 2048)
        with mock.patch.object(self.extract_disc, "CHUNK", 1024):
            self.extract_disc.extract(self.iso, game)
        for name, data in self.files.items():
            self.assertEqual((game / name).read_bytes(), data)
            self.assertFalse((game / (name + ".part")).exists())
        self.assertTrue((game / "disc-manifest.json").is_file())
        self.assertEqual(self.extract_disc.bytes_to_extract(self.iso, game), 0)

    def test_file_truncated_by_older_versions_is_completed(self):
        game = self.root / "game"
        game.mkdir()
        (game / "Default.xex").write_bytes(self.files["Default.xex"][:1000])
        self.extract_disc.extract(self.iso, game)
        self.assertEqual((game / "Default.xex").read_bytes(), self.files["Default.xex"])

    def test_different_existing_file_is_never_replaced(self):
        game = self.root / "game"
        game.mkdir()
        for content in (b"modded", self.files["small.bin"] + b"more"):
            (game / "small.bin").write_bytes(content)
            with self.assertRaisesRegex(ValueError, "small.bin"):
                self.extract_disc.extract(self.iso, game)
            self.assertEqual((game / "small.bin").read_bytes(), content)

    def test_unsafe_names_are_rejected(self):
        for name in ("C:evil.txt", "file:stream", "NUL", "con.txt", "Com1.dat", "LPT9", "trail.",
                     "trail ", "a?b", "a*b", 'a"b', "a<b", "a|b", "tab\tname", "", ".", "..", "a/b", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.extract_disc.check_name(name)
        for name in ("Default.xex", "enUS_Act5.cpk", "CPKs", "CONSOLE.txt", "nul_data", ".hidden"):
            self.assertEqual(self.extract_disc.check_name(name), name)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            fake_disc(self.iso, {"C:evil.txt": b"x"})
            self.extract_disc.extract(self.iso, self.root / "game")
        self.assertFalse((self.root / "game" / "C:evil.txt").exists())



class BuildSpeedTests(BuildClientTests):
    """Work started ahead of its step, and the compact registration function."""

    def write_generated(self, calls, table):
        generated = self.root / "generated"
        generated.mkdir(exist_ok=True)
        (generated / "diablo3_register.cpp").write_text(
            '#include "diablo3_init.h"\n\nvoid diablo3_RegisterFunctions(rex::runtime::IModuleRegistrar* registrar) {\n\n'
            + "".join(f"  registrar->SetFunction({a}, {n});\n" for a, n in calls) + "}\n\n")
        (generated / "diablo3_init.cpp").write_text(
            "PPCFuncMapping PPCFuncMappings[] = {\n"
            + "".join(f"\t{{ {a}, {n} }},\n" for a, n in table) + "\t{ 0, nullptr }\n};\n")
        return generated

    def test_registration_becomes_a_loop_only_over_an_identical_table(self):
        import apply_generated_patches
        calls = [("0x823B0000", "sub_823B0000"), ("0x823B0010", "sub_823B0010"), ("0x8325A2F8", "__imp__NtCreateTimer")]
        generated = self.write_generated(calls, calls)
        self.assertTrue(apply_generated_patches.compact_registration(generated))
        text = (generated / "diablo3_register.cpp").read_text()
        self.assertNotIn("sub_823B0010", text)
        self.assertIn("mapping = PPCFuncMappings; mapping->host; ++mapping", text)
        self.assertTrue(text.startswith('#include "diablo3_init.h"'))
        self.assertTrue(text.rstrip().endswith("}"))
        self.assertTrue(apply_generated_patches.compact_registration(generated))  # already compact
        self.assertEqual(text, (generated / "diablo3_register.cpp").read_text())
        for table in (calls[:-1], calls[::-1], [calls[0], ("0x823B0010", "sub_other"), calls[2]]):
            generated = self.write_generated(calls, table)
            before = (generated / "diablo3_register.cpp").read_text()
            self.assertFalse(apply_generated_patches.compact_registration(generated))
            self.assertEqual(before, (generated / "diablo3_register.cpp").read_text())

    def early_plan(self, stamped, **overrides):
        args = self.args(**{"variants": ["base", "update", "update-plain"], **overrides})
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, update_ready=mock.DEFAULT,
                                 sdk_installed=mock.DEFAULT, missing_tools=mock.DEFAULT,
                                 check_free_space=mock.DEFAULT, verify_iso=mock.DEFAULT,
                                 converter_state=mock.DEFAULT) as mocks, \
                mock.patch.object(build_client.codegen_title_update, "stamp_current", return_value=stamped):
            mocks["base_ready"].return_value = False
            mocks["update_ready"].return_value = True
            mocks["sdk_installed"].return_value = False
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = "missing"
            return build_client.plan(args)

    def test_independent_work_starts_ahead_of_its_step(self):
        steps = self.early_plan(stamped=False, iso=self.root / "disc.iso")
        titles = [title for title, _ in steps]
        self.assertEqual(titles[:3], ["Extract disc image", "Build ReXGlue SDK (one-time)",
                                      "Build shader converter (one-time)"])
        # The SDK and the converter are fetched and built while the disc is extracted.
        self.assertEqual([task.name for task in steps[0].starts], ["sdk", "converter"])
        # The update sources are generated while the base variant generates and compiles.
        first = titles.index("Build Base (codegen and compile)")
        self.assertEqual([task.name for task in steps[first].starts], ["codegen-update"])
        self.assertTrue(all(not step.starts for index, step in enumerate(steps) if index not in (0, first)))
        # Current generated sources are not written again.
        steps = self.early_plan(stamped=True, iso=self.root / "disc.iso")
        self.assertEqual([task.name for step in steps for task in step.starts], ["sdk", "converter"])

    def test_basic_builds_start_no_converter(self):
        args = self.args(variants=["base-plain"], basic=True, iso=self.root / "disc.iso")
        args.basic_variants = {"base-plain"}
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, sdk_installed=mock.DEFAULT,
                                 missing_tools=mock.DEFAULT, check_free_space=mock.DEFAULT,
                                 verify_iso=mock.DEFAULT, converter_state=mock.DEFAULT) as mocks:
            mocks["base_ready"].return_value = mocks["sdk_installed"].return_value = False
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = "missing"
            steps = build_client.plan(args)
        self.assertEqual([task.name for step in steps for task in step.starts], ["sdk"])

    def test_generated_ahead_sources_are_reused_even_when_regenerating(self):
        args = self.args(variants=["base", "update"], regenerate=True)
        task = mock.Mock()
        with mock.patch.object(build_client.codegen_title_update, "stamp_current", return_value=True), \
                mock.patch.object(build_client, "run") as run:
            build_client.build_variant(args, "update", task)
            task.finish.assert_called_once()
            self.assertIn("--skip-codegen", [str(a) for a in run.call_args.args])
            build_client.build_variant(args, "base")
            self.assertNotIn("--skip-codegen", [str(a) for a in run.call_args.args])

    def test_early_output_is_held_until_its_step_and_failure_is_raised(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        (scripts / "build_client.py").write_text(
            "import sys\nprint('from', sys.argv[sys.argv.index('--task') + 1], flush=True)\n"
            "sys.exit(3 if 'converter' in sys.argv else 0)\n")
        args = self.args(game_dir_update=None)
        with mock.patch.object(build_client, "SCRIPTS", scripts), mock.patch.object(build_client, "ROOT", self.root):
            good, bad = build_client.Early(args, "sdk"), build_client.Early(args, "converter")
            good.start()
            good.process.wait()
            with mock.patch.object(build_client.sys, "stdout") as out:
                good.finish()
            self.assertEqual("".join(call.args[0] for call in out.write.call_args_list), "from sdk\n")
            with mock.patch.object(build_client.sys, "stdout"), \
                    self.assertRaises(subprocess.CalledProcessError) as raised:
                bad.finish()  # starts it when the step is reached first
            self.assertEqual(raised.exception.returncode, 3)
            good.stop(), bad.stop()  # finished tasks: nothing to end

    def test_a_running_early_task_is_stopped(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        (scripts / "build_client.py").write_text("import time\nprint('started', flush=True)\ntime.sleep(60)\n")
        with mock.patch.object(build_client, "SCRIPTS", scripts), mock.patch.object(build_client, "ROOT", self.root):
            task = build_client.Early(self.args(game_dir_update=None), "sdk")
            task.start()
            self.assertEqual(task.lines.get(timeout=20), "started\n")
            task.stop()
            self.assertIsNotNone(task.process.poll())


if __name__ == "__main__":
    unittest.main()
