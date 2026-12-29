"""Native host dispatch and manifest tests, without a game or SDK installation."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_client
import rexglue_basic as basic
import run_linux


class NativeVariantTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "port/basic"
        self.game = self.root / "USA disc"
        self.profiles = self.root / "port/src/features/versions"
        self.profiles.mkdir(parents=True)
        (self.game / "update").mkdir(parents=True)
        for name, folder, address in [("base", self.game, "823B0000"),
                                      ("update-usa", self.game / "update", "823B0100")]:
            (folder / "Default.xex").write_bytes(name.encode())
            profile = {"executable_sha256": hashlib.sha256(name.encode()).hexdigest(),
                       "functions": {"test": {"address": address}},
                       "data": {"value": {"address": "82001234"}}}
            (self.profiles / f"{name}.json").write_text(json.dumps(profile))
        mock = patch.multiple(basic, PROJECT=self.project, ROOT=self.root,
                              DISC_SHA256=hashlib.sha256(b"base").hexdigest(),
                              USA_UPDATE_SHA256=hashlib.sha256(b"update-usa").hexdigest())
        mock.start()
        self.addCleanup(mock.stop)

    def test_manifest_preserves_entrypoints_and_names(self):
        basic.write_native_manifest(self.game, self.game)
        manifest = self.project / "native_manifest.toml"
        text = manifest.read_text()
        self.assertIn('sdk_version = "0.16.0"', text)
        self.assertIn('[variant.base.entrypoint]', text)
        self.assertIn('[variant.update.entrypoint]', text)
        self.assertIn(str(self.game / "update/Default.xex"), text)
        self.assertIn('setjmp_address = 0x831583b0', text)
        self.assertIn('setjmp_address = 0x83161ad0', text)
        stamps = []
        profiles = []
        for variant, address in [("base", "823B0000"), ("update", "823B0100")]:
            profile = self.project / f"generated/profiles/{variant}.toml"
            profiles.append(profile)
            self.assertIn(f'0x{address} = {{ name = "D3_test" }}', profile.read_text())
            self.assertIn('D3_value = 0x82001234', profile.read_text())
            stamp = self.project / f"generated/native/{variant}/codegen.stamp"
            stamp.parent.mkdir(parents=True)
            stamp.touch()
            stamps.append(stamp)
        before = [p.stat().st_mtime_ns for p in [manifest, *profiles]]
        basic.write_native_manifest(self.game, self.game)
        self.assertEqual(before, [p.stat().st_mtime_ns for p in [manifest, *profiles]])
        self.assertTrue(all(p.exists() for p in stamps))
        basic.write_native_manifest(self.game, self.game, force=True)
        self.assertFalse(any(p.exists() for p in stamps))

    def test_single_and_native_manifests_use_identical_symbols(self):
        basic.write_native_manifest(self.game, self.game)
        for variant in ("base", "update"):
            relative = f"generated/profiles/{variant}.toml"
            profile = self.project / relative
            expected = profile.read_bytes()
            profile.unlink()
            folder = self.game if variant == "base" else self.game / "update"
            basic.write_manifest(self.game, folder / "Default.xex", variant == "update")
            self.assertEqual(expected, profile.read_bytes())
            self.assertIn(relative, (self.project / f"{variant}_manifest.toml").read_text())

    def test_wrong_executable_and_inconsistent_names(self):
        xex = self.game / "update/Default.xex"
        xex.write_bytes(b"unknown")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            basic.write_native_manifest(self.game, self.game)
        xex.write_bytes(b"update-usa")
        profile = self.profiles / "update-usa.json"
        profile.write_text(profile.read_text().replace('"test"', '"other"'))
        with self.assertRaisesRegex(ValueError, "matching function"):
            basic.write_native_manifest(self.game, self.game)

    def test_one_host_two_entries(self):
        args = argparse.Namespace(basic=True, native_variants=True, title_update=None,
                                  game_dir=self.game, state_dir=self.root, probe=False, render_smoke=False)
        base = run_linux.launch_command(args, [])
        args.title_update = "usa"
        update = run_linux.launch_command(args, [])
        self.assertEqual(Path(base[0]), basic.NATIVE_BUILD / "diablo3")
        self.assertEqual(base[0], update[0])
        self.assertIn("--title.entry=Default.xex", base)
        self.assertIn("--title.entry=update/Default.xex", update)
        self.assertIn(f"--title.update_root={self.game / 'update'}", update)
        self.assertFalse(any(a.startswith("--title.update_root=") for a in base))

    def test_single_native_build_step(self):
        with (patch.object(build_client, "HOST", "linux"),
              patch.object(build_client, "base_ready", return_value=True),
              patch.object(build_client, "update_ready", return_value=True),
              patch.object(build_client, "missing_tools", return_value=[]),
              patch.object(build_client, "check_free_space"),
              patch.object(build_client, "sdk_installed", return_value=True),
              patch.object(build_client.shutil, "which", side_effect=lambda tool: tool),
              patch.object(build_client.game_bin, "stage") as publish,
              patch.object(build_client, "run") as run):
            for shared in (False, True):
                run.reset_mock()
                publish.reset_mock()
                flags = ["--shared-guest"] if shared else []
                build_client.main(["--basic", "--native-variants", "--game-dir", str(self.game),
                                   "--game-dir-update", str(self.game), *flags])
                publish.assert_called_once_with(basic.native_build_dir(shared), self.game, "native", shared, "basic")
                configure, compile_ = run.call_args_list
                self.assertIn("-DSOULS_NATIVE_VARIANTS=ON", configure.args)
                self.assertIn("-DSOULS_SHARE_NATIVE=" + ("ON" if shared else "OFF"), configure.args)
                self.assertIn(basic.native_build_dir(shared), compile_.args)
            run.reset_mock()
            build_client.main(["--native-variants", "--game-dir", str(self.game)])
            configure, compile_ = run.call_args_list
            self.assertIn("-DSOULS_SHARE_NATIVE=OFF", configure.args)
            self.assertIn("diablo3_pc", compile_.args)

    def test_combined_host_has_its_own_build_and_launch_path(self):
        args = argparse.Namespace(basic=True, legacy_sdk=False, shared_guest=True, native_variants=True,
                                  title_update=None, game_dir=self.game, game_dir_update=None,
                                  state_dir=self.root, probe=False, render_smoke=False, regenerate=False,
                                  cmake="cmake", sdk_prefix=self.root, jobs=4, variants=["base-plain", "update-plain"])
        commands = []
        basic.build_native(args, lambda *cmd: commands.append(cmd))
        self.assertIn("-DSOULS_SHARE_NATIVE=ON", commands[0])
        self.assertIn("SOULS_BUILD_JOBS=4", commands[1])
        build = build_client.variant_build_dir(args, "base-plain")
        self.assertNotEqual(build, basic.NATIVE_BUILD)
        self.assertIn(build, commands[1])
        for args.title_update in (None, "usa"):
            self.assertEqual(Path(run_linux.launch_command(args, [])[0]), build / "diablo3")

    def test_cross_platform_build_client_uses_sdk_016_for_single_and_paired_shadow(self):
        for system, host, prefix in [("win32", "win", "win"), ("darwin", "macos", "macos-arm64")]:
            with (patch.multiple(build_client, HOST=host, WINDOWS=host=="win", MACOS=host=="macos"),
                  patch.object(sys, "platform", system), patch.object(basic, "NATIVE_PLATFORM", prefix),
                  patch.object(build_client.build_windows, "add_tool_paths"),
                  patch.object(build_client, "base_ready", return_value=True),
                  patch.object(build_client, "update_ready", return_value=True),
                  patch.object(build_client, "missing_tools", return_value=[]),
                  patch.object(build_client, "check_free_space"),
                  patch.object(build_client, "sdk_installed", return_value=True),
                  patch.object(build_client, "converter_state", return_value="current"),
                  patch.object(build_client.shutil, "which", side_effect=lambda tool: tool),
                  patch.object(basic, "stage_shadow"),
                  patch.object(build_client.game_bin, "stage") as publish,
                  patch.object(build_client, "run") as run):
                flags = ["--shadow", "--game-dir", str(self.game)]
                build_client.main(flags + ["--native-variants", "--shared-guest"])
                paired = self.root / f"port/out/build/{prefix}-native-shared-016/shadow"
                publish.assert_called_once_with(paired, self.game, "native", True, "shadow")
                self.assertIn("-DSOULS_SHARE_NATIVE=ON", run.call_args_list[0].args)
                self.assertFalse(any("fuse-ld" in str(x) for x in run.call_args_list[0].args))
                build_client.main(flags + ["--variants", "update"])
                single = self.root / f"port/out/build/{prefix}-basic-update-016/shadow"
                publish.assert_called_with(single, self.game, "update", False, "shadow")
                self.assertIn("diablo3_shadow", run.call_args.args)

    def test_linux_arm64_toolchain_and_build_paths(self):
        args = argparse.Namespace(cmake="cmake", sdk_prefix=self.root)
        with patch.object(sys, "platform", "linux"), patch.object(basic, "NATIVE_PLATFORM", "linux-arm64"):
            build = basic.native_build_dir(True)
            commands = []
            basic.configure_pair(args, lambda *cmd: commands.append(cmd), self.project, build)
            self.assertEqual(basic.build_dir(False).name, "linux-arm64-basic-016")
            self.assertEqual(build.name, "linux-arm64-native-shared-016")
            self.assertIn("-DCMAKE_CXX_FLAGS=-march=armv8-a", commands[0])
            self.assertIn("-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld", commands[0])
            with patch.object(basic, "lock", return_value={"architecture": "x86-64-v2"}):
                self.assertEqual(basic.build_identity()["architecture"], "armv8-a")

    def test_apple_silicon_native_toolchain(self):
        args = argparse.Namespace(cmake="cmake", sdk_prefix=self.root)
        with patch.object(basic.sys, "platform", "darwin"), patch.object(basic, "NATIVE_PLATFORM", "macos-arm64"):
            build = basic.native_build_dir(True)
            commands = []
            basic.configure_pair(args, lambda *cmd: commands.append(cmd), self.project, build)
        self.assertEqual(build.name, "macos-arm64-native-shared-016")
        self.assertIn("-DCMAKE_CXX_FLAGS=-mcpu=apple-m1", commands[0])
        self.assertFalse(any("fuse-ld" in str(arg) for arg in commands[0]))

    def test_shared_pc_build_reuses_one_target_for_both_titles(self):
        args = argparse.Namespace(game_dir=self.game, game_dir_update=None, sdk_prefix=self.root,
                                  cmake="cmake", jobs=4, regenerate=False, shared_guest=True,
                                  native_variants=True, legacy_sdk=False)
        for variants, expected in [
            (["base", "update"], ["diablo3_pc"]),
            (["base", "update", "base-plain", "update-plain"], ["diablo3", "diablo3_pc"]),
        ]:
            args.variants = variants
            commands = []
            basic.build_native(args, lambda *cmd: commands.append(list(cmd)))
            configure, compile_ = commands
            self.assertIn("-DSOULS_ENABLE_EXTRA_FEATURES=ON", configure)
            self.assertIn(f"-DSOULS_XEX_base={self.game / 'Default.xex'}", configure)
            self.assertIn(f"-DSOULS_XEX_update={self.game / 'update/Default.xex'}", configure)
            self.assertEqual(compile_[compile_.index("--target") + 1:], expected)

    def test_normal_and_extras_dispatch(self):
        args = argparse.Namespace(basic=False, plain=False, legacy_sdk=False, shared_guest=True,
                                  native_variants=True, game_dir=self.game, state_dir=self.root,
                                  probe=False, render_smoke=False)
        for args.title_update, title in [(None, "base"), ("usa", "update")]:
            args.extra_features = False
            normal = run_linux.launch_command(args, [])
            args.extra_features = True
            extras = run_linux.launch_command(args, [])
            host = build_client.variant_build_dir(args, title)
            self.assertEqual(host, basic.native_build_dir(True) / "normal")
            self.assertEqual(Path(normal[0]), host / "diablo3")
            self.assertEqual(normal[0], extras[0])
            self.assertNotIn("--pc.extra_features=true", normal)
            self.assertIn("--pc.extra_features=true", extras)
            self.assertEqual(any(a.startswith("--title.update_root=") for a in extras), bool(args.title_update))

    def test_shadow_build_and_launch_paths(self):
        with (patch.multiple(build_client, HOST="linux", WINDOWS=False, MACOS=False),
              patch.object(build_client, "base_ready", return_value=True),
              patch.object(build_client, "update_ready", return_value=True),
              patch.object(build_client, "missing_tools", return_value=[]),
              patch.object(build_client, "check_free_space"),
              patch.object(build_client, "sdk_installed", return_value=True),
              patch.object(build_client, "converter_state", return_value="current"),
              patch.object(build_client.shutil, "which", side_effect=lambda tool: tool),
              patch.object(basic, "stage_shadow") as stage,
              patch.object(build_client.game_bin, "stage") as publish,
              patch.object(build_client, "run") as run):
            for native, shared in [(True, False), (True, True), (False, True)]:
                run.reset_mock()
                stage.reset_mock()
                publish.reset_mock()
                flags = ["--native-variants"] if native else []
                if shared:
                    flags.append("--shared-guest")
                build_client.main(["--shadow", "--game-dir", str(self.game), *flags])
                self.assertEqual(publish.call_count, 1 if native else 2)
                configure, compile_ = run.call_args_list[-2:]
                self.assertIn("-DSOULS_SHADOW_016=ON", configure.args)
                targets = compile_.args[compile_.args.index("--target") + 1:]
                if native:
                    self.assertEqual(targets, ("diablo3_shadow",))
                    stage.assert_called_once_with(basic.native_build_dir(shared) / "shadow")
                else:
                    self.assertEqual(targets, ("shadow_base", "shadow_update"))
                    self.assertEqual(stage.call_count, 2)
                    for generate in run.call_args_list[:-2]:
                        self.assertIn("--codegen-only", generate.args)
                        self.assertNotIn("--shadow", generate.args)
                for update in (False, True):
                    args = argparse.Namespace(native_variants=native, shared_guest=shared,
                                              shadow=True, basic=False, plain=False, legacy_sdk=False,
                                              game_dir=self.game, state_dir=self.root, probe=False,
                                              title_update="usa" if update else None, render_smoke=False)
                    host = (basic.native_build_dir(shared) if native else
                            basic.SHARED_BUILD / ("update" if update else "base")) / "shadow"
                    stage.assert_any_call(host)
                    self.assertEqual(Path(run_linux.launch_command(args, [])[0]), host / "diablo3")
