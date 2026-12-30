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
import stage_title_update
from stage_title_update import verify_patch_source


class LinuxToolsTests(unittest.TestCase):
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
        values = dict(shadow=False, iso=None, title_update=None, variants=["base"], data_only=False,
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

class ShaderConverterTests(BuildClientTests):
    """Only Shadow needs the separately pinned shader converter."""

    def plan(self, state="current", sdk=True, **overrides):
        args = self.args(**{"shadow": True, **overrides})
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

    def test_normal_and_basic_skip_converter(self):
        for variant in ("base", "base-plain"):
            _, steps = self.plan("missing", variants=[variant], shadow=False, no_sdk_download=True)
            self.assertEqual(len(steps), 1)
            self.assertTrue(steps[0].startswith("Build Base"))

    def test_status_reports_the_converter(self):
        with mock.patch.object(build_client, "converter_state", return_value="stale"), \
                mock.patch.object(build_client, "sdk_state", return_value="current"), \
                mock.patch("builtins.print") as printed, \
                mock.patch("sys.argv", ["build_client.py", "--shadow", "--print-sdk-status"]):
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
        self.sdk = self.root / "tools/sdk"
        self.commands = []

    def run_command(self, *args):
        self.commands.append([str(arg) for arg in args])
        subprocess.run([str(arg) for arg in args], check=True, capture_output=True)

    def build(self, commit):
        sdk_patches.checkout_pinned(self.sdk, str(self.upstream), commit, self.run_command)

    def test_repeat_checkout_keeps_local_files(self):
        self.build(self.first)
        local = self.sdk / "local.cpp"
        local.write_text("local")
        self.build(self.first)
        self.assertEqual(local.read_text(), "local")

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

    def early_plan(self, **overrides):
        args = self.args(**{"variants": ["base", "update"], "shadow": True, **overrides})
        with mock.patch.multiple(build_client, base_ready=mock.DEFAULT, update_ready=mock.DEFAULT,
                                 sdk_installed=mock.DEFAULT, missing_tools=mock.DEFAULT,
                                 check_free_space=mock.DEFAULT, verify_iso=mock.DEFAULT,
                                 converter_state=mock.DEFAULT) as mocks:
            mocks["base_ready"].return_value = False
            mocks["update_ready"].return_value = True
            mocks["sdk_installed"].return_value = False
            mocks["missing_tools"].return_value = []
            mocks["converter_state"].return_value = "missing"
            return build_client.plan(args)

    def test_independent_work_starts_ahead_of_its_step(self):
        steps = self.early_plan(iso=self.root / "disc.iso")
        titles = [title for title, _ in steps]
        self.assertEqual(titles[:3], ["Extract disc image", "Build ReXGlue SDK (one-time)",
                                      "Build shader converter (one-time)"])
        # The SDK and the converter are fetched and built while the disc is extracted.
        self.assertEqual([task.name for task in steps[0].starts], ["sdk", "converter"])
        self.assertTrue(all(not step.starts for step in steps[1:]))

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
