"""Tests for the stock SDK path. No game assets or SDK checkout required."""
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


class RexGlueBasicTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.game = self.root / "USA disc"

    def test_archive_and_launcher_pin_matches_submodule(self):
        if not (basic.ROOT / ".git").exists():
            self.skipTest("Source archive")
        fallback = json.loads((basic.PROJECT / "rexglue.lock.json").read_text())
        self.assertEqual(basic.lock(), fallback)
        url = subprocess.check_output(
            ["git", "config", "-f", basic.ROOT / ".gitmodules", "--get",
             f"submodule.{basic.SUBMODULE}.url"], text=True).strip()
        self.assertEqual(url, fallback["repository"])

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
        (dep / "data").write_text("original")
        commit(dep)
        run("git", "-C", sdk, "submodule", "add", dep, "nested")
        revision = commit(sdk)
        run("git", "-C", parent, "submodule", "add", sdk, basic.SUBMODULE)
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
            data = source / "nested/data"
            self.assertEqual(data.read_text(), "original")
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
            build_client.main(["--rexglue-016", "--print-sdk-status"])
        status = json.loads(output.call_args.args[0])
        self.assertEqual(status["commit"], basic.lock()["commit"])
        self.assertNotIn("converter", status)

    def test_sdk_identity_is_separate(self):
        args = argparse.Namespace(rexglue_016=True, sdk_prefix=self.root)
        with patch.object(basic, "PREFIX", self.root), patch.object(build_client, "WINDOWS", False):
            self.assertEqual(build_client.sdk_state(args), "missing")
            (self.root / "bin").mkdir()
            (self.root / "bin/rexglue").touch()
            self.assertEqual(build_client.sdk_state(args), "stale")
            stamp = self.root / build_client.sdk_patches.STAMP
            stamp.write_text(json.dumps(basic.lock()))
            self.assertEqual(build_client.sdk_state(args), "current")
            stamp.write_text(json.dumps(build_client.sdk_patches.lock()))
            self.assertEqual(build_client.sdk_state(args), "stale")

    def test_launch_matches_overlay_and_respects_runtime_overrides(self):
        args = argparse.Namespace(basic=True, game_dir=self.game, state_dir=self.root,
                                  title_update=None, probe=False, render_smoke=False)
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
        args = argparse.Namespace(basic=False, rexglue_016=True, extra_features=False,
                                  plain=False, game_dir=self.game, state_dir=self.root,
                                  title_update=None, probe=False, render_smoke=False)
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

    def test_force_codegen_once_per_title_in_either_host_order(self):
        args = argparse.Namespace(game_dir=self.game, game_dir_update=None, sdk_prefix=self.root, jobs=2,
                                  cmake="cmake", rexglue_016=True, regenerate=True)
        with patch.object(build_client, "WINDOWS", False), patch.object(build_client, "MACOS", False), \
                patch.object(build_client, "run") as run:
            for variant in ("base-plain", "update", "base", "update-plain"):
                build_client.build_variant(args, variant)
        self.assertEqual(["--regenerate" in call.args for call in run.call_args_list],
                         [True, True, False, False])

    def test_stock_normal_build_skips_shadow_and_legacy_codegen(self):
        with patch.object(build_client, "HOST", "linux"), patch.object(build_client, "WINDOWS", False), \
                patch.object(build_client, "MACOS", False), patch.object(build_client, "base_ready", return_value=True), \
                patch.object(build_client, "update_ready", return_value=True), \
                patch.object(build_client, "missing_tools", return_value=[]), \
                patch.object(build_client, "check_free_space"), patch.object(build_client, "sdk_installed", return_value=True), \
                patch.object(build_client, "converter_state", side_effect=AssertionError), \
                patch.object(build_client.codegen_title_update, "stamp_current", side_effect=AssertionError), \
                patch.object(build_client, "run") as run:
            build_client.main(["--rexglue-016", "--variants", "base,update", "--no-sdk-download"])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertIn("--rexglue-016", call.args)
            self.assertNotIn("--basic", call.args)
            self.assertNotIn("--no-extra-features", call.args)
