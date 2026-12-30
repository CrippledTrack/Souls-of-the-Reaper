"""Staged game installs must be movable and independent of build directories."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import game_bin
import run_linux


class GameBinTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.host = self.root / "build"
        self.game = self.root / "game"
        self.host.mkdir()
        for file in ("diablo3", "librexapp.so", "libSDL3.so.0", "CMakeCache.txt"):
            (self.host / file).write_text(file)
        for mock in (patch.object(sys, "platform", "linux"), patch.dict(os.environ, SOTR_BUILD_CHANNEL="stable")):
            mock.start()
            self.addCleanup(mock.stop)

    def test_linux_arm64_staging_does_not_replace_or_select_x64(self):
        with patch("platform.machine", return_value="x86_64"):
            game_bin.stage(self.host, self.game, "native", True, "basic")
            x64 = game_bin.find(self.game, False, "basic")
        with patch("platform.machine", return_value="aarch64"):
            self.assertIsNone(game_bin.find(self.game, False, "basic"))
            game_bin.stage(self.host, self.game, "native", True, "basic")
            arm = game_bin.find(self.game, True, "basic")
            self.assertEqual(arm, self.game / "bin/linux-arm64/diablo3-basic")
        self.assertTrue(x64.is_file())
        self.assertNotEqual(x64, arm)

    def test_windows_and_mac_shadow_runtime(self):
        for system, machine, arch, exe, runtime, tools in [
            ("win32", "AMD64", "windows-x64", "diablo3-shadow.exe", ["rexapp.dll", "SDL3.dll"],
             ["XenosRecomp.exe", "dxcompiler.dll", "dxil.dll", "shader_common.h"]),
            ("darwin", "arm64", "macos-arm64", "diablo3-shadow", ["vulkan/lib/libMoltenVK.dylib"],
             ["XenosRecomp", "libdxcompiler.dylib", "shader_common.h"]),
        ]:
            with patch.object(sys, "platform", system), patch("platform.machine", return_value=machine):
                (self.host / "diablo3.exe").touch()
                for item in runtime:
                    (self.host / item).parent.mkdir(parents=True, exist_ok=True)
                    (self.host / item).touch()
                (self.host / "xenosrecomp").mkdir(exist_ok=True)
                for name in tools:
                    (self.host / "xenosrecomp" / name).touch()
                game_bin.stage(self.host, self.game, "native", True, "shadow")
                folder = self.game / "bin" / arch
                for item in runtime:
                    self.assertTrue((folder / item).is_file())
                for update in (False, True):
                    self.assertEqual(game_bin.find(self.game, update, "shadow"), folder / exe)
                (folder / "xenosrecomp" / tools[1]).unlink()
                self.assertIsNone(game_bin.find(self.game, False, "shadow"))

    def test_moved_native_host_and_explicit_selection(self):
        game_bin.stage(self.host, self.game, "base", False, "normal")
        game_bin.stage(self.host, self.game, "native", True, "normal")
        shutil.rmtree(self.host)
        game = self.game.rename(self.root / "Moved Game")
        folder = game_bin.bin_dir(game)
        self.assertFalse((folder / "CMakeCache.txt").exists())
        args = argparse.Namespace(game_dir=game, state_dir=self.root / "saves",
                                  basic=False, plain=False, title_update=None)
        self.assertEqual(Path(run_linux.launch_command(args, [])[0]), folder / "diablo3")
        self.assertEqual(game_bin.find(game, True, "normal"), folder / "diablo3")
        self.assertIsNone(game_bin.find(game, False, "normal", native=True))
        (folder / "diablo3").unlink()
        self.assertEqual(game_bin.find(game, False, "normal"), folder / "diablo3-base")
        self.assertIsNone(game_bin.find(game, True, "normal"))
        (folder / "librexapp.so").unlink()
        self.assertIsNone(game_bin.find(game, False, "normal"))

    def test_channel_isolation_and_missing_converter(self):
        game_bin.stage(self.host, self.game, "update", False, "basic")
        with patch.dict(os.environ, SOTR_BUILD_CHANNEL="development"):
            self.assertIsNone(game_bin.find(self.game, True, "basic"))
        converter = self.host / "xenosrecomp"
        converter.mkdir()
        for name in game_bin.converter_files():
            (converter / name).touch()
        game_bin.stage(self.host, self.game, "update", False, "shadow")
        exe = game_bin.find(self.game, True, "shadow")
        self.assertEqual(exe.name, "diablo3-update-shadow")
        (exe.parent / "xenosrecomp/shader_common.h").unlink()
        self.assertIsNone(game_bin.find(self.game, True, "shadow"))
        self.assertIsNotNone(game_bin.find(self.game, True, "basic"))

    def test_failed_stage_preserves_install(self):
        game_bin.stage(self.host, self.game, "base", False, "normal")
        exe = game_bin.find(self.game, False, "normal")
        (self.host / "diablo3").unlink()
        (self.host / "librexapp.so").write_text("new runtime")
        with self.assertRaises(FileNotFoundError):
            game_bin.stage(self.host, self.game, "base", False, "normal")
        self.assertEqual(exe.read_text(), "diablo3")
        self.assertEqual((exe.parent / "librexapp.so").read_text(), "librexapp.so")
