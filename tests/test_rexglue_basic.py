"""Tests for the 0.16 SDK path. No game assets or SDK checkout required."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_client
import rexglue_basic as basic
import run_linux
import isolated_patches
import shader_converter


class RexGlueBasicTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.game = self.root / "USA disc"

    def test_linux_arm64_converter_supplies_dxc_in_the_isolated_copy_only(self):
        libs = self.root / "dxc"
        libs.mkdir()
        source = self.root / "workspace/source"
        target = source / "thirdparty/dxc-bin/lib/arm64"
        with patch("platform.system", return_value="Linux"), patch.dict(os.environ, SOTR_DXC_LIB_DIR=str(libs)):
            with patch("platform.machine", return_value="x86_64"):
                shader_converter.stage_linux_arm64_dxc(source)
                self.assertFalse(target.exists())
            with patch("platform.machine", return_value="aarch64"):
                (libs / "libdxcompiler.so").write_bytes(b"compiler")
                with self.assertRaisesRegex(ValueError, "SOTR_DXC_LIB_DIR"):
                    shader_converter.stage_linux_arm64_dxc(source)
                self.assertFalse(target.exists())
                (libs / "libdxil.so").write_bytes(b"dxil")
                shader_converter.stage_linux_arm64_dxc(source)
                self.assertEqual((target / "libdxil.so").read_bytes(), b"dxil")
                self.assertEqual((target / "libdxcompiler.so").read_bytes(), b"compiler")

    def test_archive_and_launcher_pin_matches_submodule(self):
        if not (basic.ROOT / ".git").exists():
            self.skipTest("Source archive")
        fallback = json.loads((basic.PROJECT / "rexglue.lock.json").read_text())
        self.assertEqual(basic.lock(), fallback)
        url = subprocess.check_output(
            ["git", "config", "-f", basic.ROOT / ".gitmodules", "--get",
             f"submodule.{basic.SUBMODULE}.url"], text=True).strip()
        self.assertEqual(url, fallback["repository"])

    def test_optional_converter_pin_matches_archive_and_skips_recursive_updates(self):
        pinned = json.loads(shader_converter.LOCK.read_text())
        self.assertEqual(shader_converter.lock(), pinned)
        key = "submodule." + shader_converter.SUBMODULE
        for setting, value in [(".url", pinned["repository"]), (".update", "none")]:
            self.assertEqual(subprocess.check_output(
                ["git", "config", "-f", basic.ROOT / ".gitmodules", "--get", key + setting],
                text=True).strip(), value)

    @patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file"})
    def test_fresh_submodule_with_nested_dependency_and_local_edits(self):
        def run(*args):
            return subprocess.check_output(list(map(str, args)), text=True, stderr=subprocess.PIPE).strip()

        def commit(path):
            run("git", "-C", path, "add", ".")
            run("git", "-C", path, "-c", "user.name=Test", "-c", "user.email=test@example.org",
                "-c", "commit.gpgsign=false", "commit", "-m", "fixture")
            return run("git", "-C", path, "rev-parse", "HEAD")

        dep, sdk, parent, root = (self.root / p for p in ("dep", "sdk", "parent", "fresh clone"))
        for repo in (dep, sdk, parent):
            run("git", "init", repo)
        (dep / "data").write_text("original\n")
        commit(dep)
        run("git", "-C", sdk, "submodule", "add", dep, "nested")
        revision = commit(sdk)
        run("git", "-C", parent, "submodule", "add", sdk, basic.SUBMODULE)
        optional = shader_converter.SUBMODULE
        run("git", "-C", parent, "submodule", "add", sdk, optional)
        run("git", "-C", parent, "config", "-f", ".gitmodules", f"submodule.{optional}.update", "none")
        (parent / "rexglue.lock.json").write_text(json.dumps({"commit": "archive-only"}))
        commit(parent)
        run("git", "clone", parent, root)
        source = root / basic.SUBMODULE
        with patch.multiple(basic, ROOT=root, PROJECT=root, SOURCE=source):
            pinned = basic.lock()
            self.assertEqual(pinned["commit"], revision)
            self.assertFalse((source / ".git").exists())
            basic.prepare_sdk(source, pinned, run)
            basic.prepare_sdk(source, pinned, lambda *args: self.fail(f"Unexpected update: {args}"))
            converter = root / optional
            run("git", "-C", root, "submodule", "update", "--init", "--recursive")
            self.assertFalse((converter / ".git").exists())
            pin = isolated_patches.lock(root, optional, root / "rexglue.lock.json")
            self.assertEqual(pin["commit"], revision)
            isolated_patches.prepare(root, optional, converter, pin, run)
            self.assertEqual((converter / "nested/data").read_text(), "original\n")
            self.assertEqual(run("git", "-C", converter, "status", "--porcelain"), "")
            data = source / "nested/data"
            self.assertEqual(data.read_text(), "original\n")
            with patch.object(basic, "PATCH_DIR", root):
                fix = root / "01.patch"
                fix.write_text("--- a/nested/data\n+++ b/nested/data\n@@ -1 +1 @@\n-original\n+patched\n")
                workspace = root / "out"
                patches = basic.build_identity()["patches"]
                staged = basic.stage_sdk(source, workspace, patches)
                self.assertFalse((staged / "nested/.git").exists())
                self.assertEqual((staged / "nested/data").read_text(), "patched\n")
                timestamp = (staged / "nested/data").stat().st_mtime_ns
                basic.stage_sdk(source, workspace, patches)
                self.assertEqual((staged / "nested/data").stat().st_mtime_ns, timestamp)
                fix.write_text("bad patch")
                self.assertNotEqual(patches, basic.build_identity()["patches"])
                with self.assertRaisesRegex(ValueError, "Cannot apply 01.patch"):
                    basic.stage_sdk(source, workspace, basic.build_identity()["patches"])
                self.assertEqual((staged / "nested/data").read_text(), "patched\n")
                basic.stage_sdk(source, workspace, {})
                self.assertEqual((staged / "nested/data").read_text(), "original\n")
                self.assertEqual(run("git", "-C", source, "status", "--porcelain"), "")
            data.write_text("local edit")
            with self.assertRaisesRegex(ValueError, "Local changes"):
                basic.prepare_sdk(source, pinned, run)
            self.assertEqual(data.read_text(), "local edit")
        with patch.multiple(basic, ROOT=self.root, PROJECT=root):
            self.assertEqual(basic.lock()["commit"], "archive-only")

    def test_distinct_manifests_and_rebuilds(self):
        with patch.object(basic, "PROJECT", self.root):
            for update, variant, address in [(False, "base", "831583b0"), (True, "update", "83161ad0")]:
                xex = (self.game / "update" if update else self.game) / "Default.xex"
                basic.write_manifest(self.game, xex, update)
                manifest = self.root / f"{variant}_manifest.toml"
                text = manifest.read_text()
                self.assertIn('sdk_version = "0.16.0"', text)
                self.assertIn(f'file_path = "{xex.as_posix()}"', text)
                self.assertIn(f'setjmp_address = 0x{address}', text)
                self.assertIn(f'"{variant}-switch.toml"', text)
                stamp = self.root / "generated" / variant / "codegen.stamp"
                stamp.parent.mkdir(parents=True)
                stamp.touch()
                basic.write_manifest(self.game, xex, update)
                self.assertTrue(stamp.exists())
                basic.write_manifest(self.game, xex, update, force=True)
                self.assertFalse(stamp.exists())

    def test_launcher_sdk_report_omits_converter(self):
        with patch.object(build_client, "HOST", "linux"), patch("builtins.print") as output:
            build_client.main(["--print-sdk-status"])
        status = json.loads(output.call_args.args[0])
        self.assertEqual(status["commit"], basic.lock()["commit"])
        self.assertNotIn("converter", status)

    def test_sdk_identity_is_separate(self):
        args = argparse.Namespace(sdk_prefix=self.root)
        with patch.object(basic, "PREFIX", self.root), patch.object(build_client, "WINDOWS", False):
            self.assertEqual(build_client.sdk_state(args), "missing")
            (self.root / "bin").mkdir()
            (self.root / "bin/rexglue").touch()
            self.assertEqual(build_client.sdk_state(args), "stale")
            stamp = self.root / build_client.sdk_patches.STAMP
            stamp.write_text(json.dumps(basic.lock()))
            self.assertEqual(build_client.sdk_state(args), "stale")
            stamp.write_text(json.dumps(basic.build_identity()))
            self.assertEqual(build_client.sdk_state(args), "current")
            stamp.write_text(json.dumps({"commit": "outdated"}))
            self.assertEqual(build_client.sdk_state(args), "stale")

    def test_launch_matches_overlay_and_respects_runtime_overrides(self):
        args = argparse.Namespace(basic=True, game_dir=self.game, state_dir=self.root,
                                  title_update=None)
        base = run_linux.launch_command(args, [])
        self.assertIn("--title.entry=Default.xex", base)
        self.assertIn("--runtime.title_memory_mb=0", base)
        args.title_update = "usa"
        (self.game / "update").mkdir(parents=True)
        (self.game / "update/Default.xex").touch()
        update = run_linux.launch_command(args, ["--runtime.title_memory_mb=512"])
        self.assertNotEqual(base[0], update[0])
        self.assertIn("--title.entry=update/Default.xex", update)
        self.assertIn(f"--title.update_root={self.game / 'update'}", update)
        self.assertNotIn("--runtime.title_memory_mb=0", update)

    def test_normal_and_extras_share_a_host_and_only_extras_loads_saved_options(self):
        args = argparse.Namespace(basic=False, extra_features=False,
                                  plain=False, game_dir=self.game, state_dir=self.root,
                                  title_update=None)
        (self.root / "pc-settings.ini").write_text("window_mode=1\nrender_scale=2\n")
        normal = run_linux.launch_command(args, [])
        self.assertEqual(Path(normal[0]), basic.host_dir(False, False) / "diablo3")
        self.assertFalse(any(a.startswith(("--pc.", "--gpu.", "--ui.")) for a in normal))
        args.extra_features = True
        extra = run_linux.launch_command(args, ["--pc.button_glyphs=auto"])
        self.assertEqual(normal[0], extra[0])
        for setting in ["--pc.extra_features=true", "--pc.button_glyphs=auto", "--ui.fullscreen=false",
                        "--gpu.resolution_scale_x=2", "--gpu.resolution_scale_y=2"]:
            self.assertIn(setting, extra)
        manual = run_linux.launch_command(args, ["--ui.fullscreen=true", "--gpu.resolution_scale_x=3"])
        self.assertNotIn("--ui.fullscreen=false", manual)
        self.assertNotIn("--gpu.resolution_scale_x=2", manual)
        args.extra_features = False
        args.plain = True
        self.assertEqual(Path(run_linux.launch_command(args, [])[0]), basic.build_dir(False) / "diablo3")

    def test_shadow_selects_converter_and_separate_host(self):
        with patch.object(build_client, "HOST", "linux"), patch("builtins.print") as output, \
                patch.object(build_client, "converter_state", return_value="missing"):
            build_client.main(["--shadow", "--print-sdk-status"])
        status = json.loads(output.call_args.args[0])
        self.assertEqual(status["commit"], basic.lock()["commit"])
        self.assertEqual(status["converter"]["state"], "missing")
        args = argparse.Namespace(shadow=True, game_dir=self.game,
                                  game_dir_update=None, sdk_prefix=self.root, jobs=2,
                                  cmake="cmake", regenerate=False)
        with patch.object(build_client, "WINDOWS", False), patch.object(build_client, "MACOS", False), \
                patch.object(build_client, "run") as run:
            build_client.build_variant(args, "update")
        self.assertIn("--shadow", run.call_args.args)
        self.assertEqual(build_client.variant_build_dir(args, "update"), basic.build_dir(True) / "shadow")

    def test_shadow_renderer_modes_and_saved_scale(self):
        args = argparse.Namespace(basic=False, extra_features=True, shadow=True,
                                  plain=False, game_dir=self.game, state_dir=self.root,
                                  title_update=None)
        (self.root / "pc-settings.ini").write_text("render_scale=2\n")
        solo = run_linux.launch_command(args, [])
        self.assertEqual(Path(solo[0]), basic.shadow_host_dir(False) / "diablo3")
        self.assertIn("--gpu.driver=null", solo)
        self.assertIn("--shadow.renderer_only=true", solo)
        self.assertIn("--shadow.render_height=1440", solo)
        self.assertNotIn("--gpu.resolution_scale_x=2", solo)
        args.shadow_side_by_side = True
        args.title_update = "usa"
        (self.game / "update").mkdir(parents=True)
        (self.game / "update/Default.xex").touch()
        side = run_linux.launch_command(args, ["--shadow.render_height=1080"])
        self.assertEqual(Path(side[0]), basic.shadow_host_dir(True) / "diablo3")
        self.assertIn("--gpu.driver=vulkan", side)
        self.assertIn("--shadow.renderer=true", side)
        self.assertIn("--gpu.resolution_scale_x=2", side)
        self.assertIn("--shadow.render_height=1080", side)
        self.assertNotIn("--shadow.render_height=1440", side)

    def test_force_codegen_once_per_title_in_either_host_order(self):
        args = argparse.Namespace(game_dir=self.game, game_dir_update=None, sdk_prefix=self.root, jobs=2,
                                  cmake="cmake", regenerate=True)
        with patch.object(build_client, "WINDOWS", False), patch.object(build_client, "MACOS", False), \
                patch.object(build_client, "run") as run:
            for variant in ("base-plain", "update", "base", "update-plain"):
                build_client.build_variant(args, variant)
        self.assertEqual(["--regenerate" in call.args for call in run.call_args_list],
                         [True, True, False, False])

    def test_normal_build_skips_shadow(self):
        with patch.object(build_client, "HOST", "linux"), patch.object(build_client, "WINDOWS", False), \
                patch.object(build_client, "MACOS", False), patch.object(build_client, "base_ready", return_value=True), \
                patch.object(build_client, "update_ready", return_value=True), \
                patch.object(build_client, "missing_tools", return_value=[]), \
                patch.object(build_client, "check_free_space"), patch.object(build_client, "sdk_installed", return_value=True), \
                patch.object(build_client, "converter_state", side_effect=AssertionError), \
                patch.object(build_client, "run") as run:
            build_client.main(["--variants", "base,update", "--no-sdk-download"])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertNotIn("--legacy-sdk", call.args)
            self.assertNotIn("--basic", call.args)
            self.assertNotIn("--no-extra-features", call.args)

    def test_linux_launch_defaults_to_stock_host_and_separate_saves(self):
        for flags, folder, saves in [
            ([], f"{basic.NATIVE_PLATFORM}-basic-016/normal", "souls-of-the-reaper-normal-016"),
            (["--basic"], f"{basic.NATIVE_PLATFORM}-basic-016", "souls-of-the-reaper-basic-016"),
        ]:
            with self.subTest(flags=flags), patch.object(sys, "argv", ["run_linux.py", "--game-dir", str(self.game), *flags]), \
                    patch.dict(os.environ, XDG_DATA_HOME=str(self.root)), \
                    patch.object(run_linux, "launch_command", wraps=run_linux.launch_command) as launch, \
                    patch.object(Path, "is_file", return_value=False), patch("sys.stderr"), \
                    self.assertRaises(SystemExit):
                run_linux.main()
            args, extra = launch.call_args.args
            command = run_linux.launch_command(args, extra)
            self.assertEqual(Path(command[0]), basic.ROOT / "port/out/build" / folder / "diablo3")
            self.assertEqual(args.state_dir, self.root / saves)
            self.assertIn("--runtime.title_memory_mb=0", command)

    def test_removed_sdk_flag_is_rejected(self):
        for mode in ["--native-variants", "--shared-guest", "--shadow"]:
            with patch.object(build_client, "HOST", "linux"), patch("sys.stderr"), \
                    self.assertRaises(SystemExit) as error:
                build_client.main(["--legacy-sdk", mode, "--print-sdk-status"])
            self.assertEqual(error.exception.code, 2)

    def test_linux_runner_rejects_retired_flags_before_launch(self):
        for flag in ["--legacy-sdk", "--probe", "--render-smoke", "--profile", "--import-ps3-save"]:
            with self.subTest(flag=flag), patch.object(sys, "argv", ["run_linux.py", flag]), \
                    patch("sys.stderr"), patch.object(run_linux, "launch_command") as launch, \
                    self.assertRaises(SystemExit) as error:
                run_linux.main()
            self.assertEqual(error.exception.code, 2)
            launch.assert_not_called()

    def test_update_save_directory_preserves_tu2_fallback_and_explicit_override(self):
        (self.root / "souls-of-the-reaper-tu2").mkdir()
        for flags, expected in [
            ([], "souls-of-the-reaper-tu2-normal-016"),
            (["--state-dir", str(self.root / "chosen")], "chosen"),
        ]:
            argv = ["run_linux.py", "--title-update", "usa", *flags]
            with patch.object(sys, "argv", argv), patch.dict(os.environ, XDG_DATA_HOME=str(self.root)), \
                    patch.object(run_linux, "launch_command", return_value=[str(self.root / "missing")]) as launch, \
                    patch("sys.stderr"), self.assertRaises(SystemExit):
                run_linux.main()
            self.assertEqual(launch.call_args.args[0].state_dir, self.root / expected)
