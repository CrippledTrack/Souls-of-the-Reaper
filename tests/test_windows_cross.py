"""Linux-to-Windows build regressions. No SDK, Wine or game assets required."""
import argparse
import hashlib
import zipfile
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_client
import cross_windows
import game_bin
import run_wine
import shader_converter
import rexglue_basic as basic
import windows_fxc

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


class WindowsCrossTests(unittest.TestCase):
    def test_basic_uses_target_sdk_and_preserves_target_in_early_task(self):
        with (patch.object(game_bin, "platform_dir", return_value="linux-x64"),
              patch.object(build_client, "plan", return_value=[]) as plan):
            build_client.main(["--target", "windows-x64", "--basic", "--check"])
        args = plan.call_args.args[0]
        self.assertEqual(args.variants, ["base-plain"])
        self.assertEqual(args.sdk_prefix, cross_windows.PREFIXES["windows-x64"])
        cli = build_client.task_arguments(args)
        self.assertEqual(cli[cli.index("--target") + 1], "windows-x64")
        with (patch.object(basic, "build_single") as single, patch.object(build_client, "run") as run):
            build_client.build_variant(args, "base-plain")
            single.assert_called_once()
            self.assertEqual(single.call_args.args[2:], (args.game_dir, False, True))
            run.assert_not_called()

    def test_arm64_basic_uses_separate_sdk_and_objects(self):
        with (patch.object(game_bin, "platform_dir", return_value="linux-x64"),
              patch.object(build_client, "plan", return_value=[]) as plan):
            build_client.main(["--target", "windows-arm64", "--basic", "--check"])
        args = plan.call_args.args[0]
        self.assertEqual(args.sdk_prefix.name, "rex016-windows-arm64")
        identity = basic.sdk_identity(args.target)
        self.assertEqual(identity["architecture"], "armv8-a")
        self.assertIn("windows-arm64/platform.patch", identity["patches"])
        for other in ("windows-x64", None):
            self.assertNotIn("windows-arm64/platform.patch", basic.sdk_identity(other)["patches"])
        self.assertIn("windows-arm64", build_client.task_arguments(args))
        self.assertEqual(cross_windows.environment_file(args.target).parent.name, "arm64")
        build = build_client.variant_build_dir(args, "base-plain")
        self.assertNotEqual(build, basic.build_dir(False, "windows-x64"))
        self.assertEqual(build, basic.build_dir(False, args.target))
        with patch.object(build_client, "run") as run:
            basic.configure_pair(args, run, basic.PROJECT, build)
            self.assertIn(f"-DCMAKE_TOOLCHAIN_FILE={cross_windows.toolchain(args.target)}", run.call_args.args)

    def test_arm64_wine_selects_arm64_runtime(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", SOTR_BUILD_CHANNEL="stable"):
            game = Path(tmp)
            for name in ("Default.xex", "diablo3.exe", "rexapp.dll", "SDL3.dll"):
                (game / name).touch()
            for arch in ("windows-x64", "windows-arm64"):
                game_bin.stage(game, game, "base", False, "basic", target=arch)
            with (patch.object(sys, "argv", ["run_wine.py", "--game-dir", str(game), "--basic",
                                             "--user-root", str(game / "user")]),
                  patch.object(run_wine, "DISC_SHA256", EMPTY_SHA256),
                  patch.object(run_wine.platform, "machine", return_value="aarch64"),
                  patch.object(run_wine.shutil, "which", return_value="wine"),
                  patch.object(run_wine.os, "chdir"), patch.object(run_wine.os, "execvp") as launch):
                run_wine.main()
            self.assertEqual(Path(launch.call_args.args[1][1]), game / "bin/windows-arm64/diablo3-base-basic.exe")

    def test_target_and_host_tools_are_distinct(self):
        args = argparse.Namespace(target="windows-x64", sdk_prefix=cross_windows.PREFIXES["windows-x64"], cmake="cmake")
        self.assertNotEqual(basic.build_dir(False, True), basic.build_dir(False))
        self.assertNotEqual(basic.native_build_dir(True, True), basic.native_build_dir(True))
        with patch.object(build_client, "run") as run:
            basic.configure_pair(args, run, basic.PROJECT, basic.build_dir(False, True))
            flags = run.call_args.args
            self.assertIn(f"-DCMAKE_TOOLCHAIN_FILE={cross_windows.toolchain(args.target)}", flags)
            self.assertIn(f"-DSOULS_HOST_REXGLUE={basic.PREFIX / 'bin/rexglue'}", flags)
            self.assertIn(f"-Drexglue_DIR={args.sdk_prefix / 'lib/cmake/rexglue'}", flags)

    @unittest.skipUnless(sys.platform == "linux", "msvc-wine requires Bash and Unix symlinks")
    def test_msvc_paths_and_mixed_case_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "SDK root"
            folder = root / "bin/x64"
            folder.mkdir(parents=True)
            (folder / "fxc.exe").touch()
            (folder / "msvcenv.sh").write_text(
                f'INCLUDE="z:{root}/include"\nLIB="z:{root}/lib"\nSDKBINDIR="{folder}"\n')
            (root / "include").mkdir()
            (root / "include/objbase.h").touch()
            with patch.dict("os.environ", SOTR_MSVC_ROOT=str(root)), patch.object(cross_windows, "workspace", return_value=root):
                env = cross_windows.environment()
                self.assertEqual(env["LIB"], str(root / "lib"))
                self.assertEqual(env["SOTR_FXC"], str(folder / "fxc.exe"))
                self.assertTrue((root / "aliases/ObjBase.h").samefile(root / "include/objbase.h"))

    @patch.object(run_wine.platform, "machine", return_value="x86_64")
    def test_wine_selects_combined_binary_and_passes_title_and_feature_flags(self, _machine):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", SOTR_BUILD_CHANNEL="stable"):
            game = Path(tmp)
            (game / "update").mkdir()
            for name in ("Default.xex", "update/Default.xex", "diablo3.exe", "rexapp.dll", "SDL3.dll"):
                (game / name).touch()
            game_bin.stage(game, game, "native", True, "normal", target="windows-x64")
            game_bin.stage(game, game, "base", False, "normal", target="windows-x64")
            for update in (False, True):
                for extras in (False, True):
                    cli = ["run_wine.py", "--game-dir", str(game), "--native-variants", "--shared-guest",
                           "--user-root", str(game / "test saves")]
                    if update:
                        cli.extend(["--title-update", "usa"])
                    if extras:
                        cli.append("--extra-features")
                    with (patch.object(sys, "argv", cli),
                          patch.object(run_wine, "DISC_SHA256", EMPTY_SHA256),
                          patch.object(run_wine, "USA_UPDATE_SHA256", EMPTY_SHA256),
                          patch.object(run_wine.shutil, "which", return_value="wine"),
                          patch.object(run_wine.os, "chdir"), patch.object(run_wine.os, "execvp") as launch):
                        run_wine.main()
                    flags = launch.call_args.args[1]
                    self.assertEqual(Path(flags[1]), game / "bin/windows-x64/diablo3.exe")
                    entry = "update/Default.xex" if update else "Default.xex"
                    self.assertIn(f"--title.entry={entry}", flags)
                    self.assertEqual(any(s.startswith("--title.update_root=") for s in flags), update)
                    self.assertIn(f"--pc.extra_features={str(extras).lower()}", flags)

    def test_arm64_converter_archive_and_target_isolation(self):
        self.assertNotEqual(shader_converter.workspace_for("windows-arm64"),
                            shader_converter.workspace_for("windows-x64"))
        self.assertNotIn("dxc", shader_converter._wanted("windows-x64"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "build/XenosRecomp"
            target.mkdir(parents=True)
            archive = root / shader_converter.ARM_DXC_URL.rsplit("/", 1)[1]
            with zipfile.ZipFile(archive, "w") as release:
                for name in game_bin.DXC_NOTICES:
                    release.writestr(name, name)
                for arch in ("arm64", "x64"):
                    for name in ("dxcompiler.dll", "dxil.dll"):
                        release.writestr(f"bin\\{arch}\\{name}", arch)
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                shader_converter.stage_windows_arm64_dxc(root)
            self.assertFalse(any(target.iterdir()))
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch.object(shader_converter, "ARM_DXC_SHA256", digest):
                shader_converter.stage_windows_arm64_dxc(root)
                self.assertEqual(shader_converter._wanted("windows-arm64")["dxc"], digest)
            for name in ("dxcompiler.dll", "dxil.dll"):
                self.assertEqual((target / name).read_text(), "arm64")
            for name in game_bin.DXC_NOTICES:
                self.assertEqual((target / name).read_text(), name)

    def test_shadow_cross_converter_and_wine(self):
        for target, machine in (("windows-x64", "x86_64"), ("windows-arm64", "aarch64")):
            with self.subTest(target=target), patch.object(run_wine.platform, "machine", return_value=machine):
                self.check_shadow_cross(target)

    def check_shadow_cross(self, target):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", SOTR_BUILD_CHANNEL="stable"):
            root = Path(tmp)
            game = root / "game"
            host = root / "host"
            host.mkdir()
            for name in ("diablo3.exe", "rexapp.dll", "SDL3.dll"):
                (host / name).touch()
            with patch.object(shader_converter, "workspace_for", return_value=root / "cross"):
                for path in shader_converter.files(cross=target):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
                stamp = root / "cross/build" / shader_converter.STAMP
                stamp.write_text(json.dumps(shader_converter._wanted()))
                self.assertEqual(shader_converter.state(cross=target), "stale")
                stamp.write_text(json.dumps(shader_converter._wanted(cross=target)))
                self.assertEqual(shader_converter.state(cross=target), "current")
                basic.stage_shadow(host, cross=target)
                self.assertTrue(shader_converter.staged(host, cross=target))
            game_bin.stage(host, game, "native", True, "shadow", target=target)
            (game / "Default.xex").touch()
            cli = ["run_wine.py", "--game-dir", str(game), "--native-variants", "--shared-guest",
                   "--user-root", str(root / "user"), "--shadow", "--vulkan-device", "1"]
            with (patch.object(sys, "argv", cli),
                  patch.object(run_wine, "DISC_SHA256", EMPTY_SHA256),
                  patch.object(run_wine.shutil, "which", return_value="wine"),
                  patch.object(run_wine.os, "chdir"), patch.object(run_wine.os, "execvp") as launch):
                run_wine.main()
            flags = launch.call_args.args[1]
            self.assertEqual(Path(flags[1]), game / "bin" / target / "diablo3-shadow.exe")
            self.assertIn("--gpu.driver=null", flags)
            self.assertIn("--shadow.renderer_only=true", flags)
            self.assertIn("--shadow.device=1", flags)
            tool = game / "bin" / target / "xenosrecomp/XenosRecomp.exe"
            tool.unlink()
            self.assertIsNone(game_bin.find(game, False, "shadow", target=target))

    def test_windows_runtime_stages_alongside_linux(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", SOTR_BUILD_CHANNEL="stable"):
            game = Path(tmp)
            linux = game / "bin/linux-x64/diablo3-base-basic"
            linux.parent.mkdir(parents=True)
            linux.write_bytes(b"linux")
            for name in ("diablo3.exe", "rexapp.dll", "SDL3.dll", "librexapp.so"):
                (game / name).write_bytes(b"windows")
            game_bin.stage(game, game, "base", False, "basic", target="windows-x64")
            exe = game / "bin/windows-x64/diablo3-base-basic.exe"
            self.assertEqual(exe.read_bytes(), b"windows")
            self.assertEqual(game_bin.find(game, False, "basic", target="windows-x64"), exe)
            self.assertIsNone(game_bin.find(game, True, "basic", target="windows-x64"))
            self.assertEqual(linux.read_bytes(), b"linux")
            info = json.loads(exe.with_name(exe.name + game_bin.MARKER).read_text())
            self.assertEqual(info["runtime"], ["SDL3.dll", "rexapp.dll"])

    def test_windows_fxc_translates_relative_out_of_tree_and_attached_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            shader = Path(tmp) / "test.hlsl"
            shader.touch()
            self.assertEqual(windows_fxc.translate_arg("/T"), "/T")
            self.assertEqual(windows_fxc.translate_arg("ps_5_0"), "ps_5_0")
            self.assertEqual(windows_fxc.translate_arg("/tmp/out.fxo"), r"Z:\tmp\out.fxo")
            self.assertEqual(windows_fxc.translate_arg("/Fo/tmp/out.fxo"), r"/FoZ:\tmp\out.fxo")
            self.assertEqual(windows_fxc.translate_arg(f"/Fh{shader}"),
                             "/FhZ:" + str(shader.resolve()).replace("/", "\\"))

    def test_run_wine_rejects_mismatched_xex(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", SOTR_BUILD_CHANNEL="stable"):
            game = Path(tmp)
            for name in ("Default.xex", "diablo3.exe", "rexapp.dll", "SDL3.dll"):
                (game / name).write_bytes(b"wrong")
            game_bin.stage(game, game, "base", False, "basic", target="windows-x64")
            with (patch.object(sys, "argv", ["run_wine.py", "--game-dir", str(game), "--basic"]),
                  patch.object(run_wine.platform, "machine", return_value="x86_64"),
                  patch.object(run_wine.shutil, "which", return_value="wine"),
                  self.assertRaises(SystemExit)):
                run_wine.main()


if __name__ == "__main__":
    unittest.main()
