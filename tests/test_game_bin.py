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

    def test_moved_native_host_and_explicit_selection(self):
        game_bin.stage(self.host, self.game, "base", False, "normal")
        game_bin.stage(self.host, self.game, "native", True, "normal")
        shutil.rmtree(self.host)
        game = self.game.rename(self.root / "Moved Game")
        folder = game / "bin/linux-x64"
        self.assertFalse((folder / "CMakeCache.txt").exists())
        args = argparse.Namespace(game_dir=game, state_dir=self.root / "saves", probe=False,
                                  render_smoke=False, basic=False, plain=False, title_update=None)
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
        for name in game_bin.CONVERTER:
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
