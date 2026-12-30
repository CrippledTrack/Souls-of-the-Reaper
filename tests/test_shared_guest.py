"""Small synthetic RexGlue 0.16 shards, independent of game data and SDK."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rexglue_basic
import run_linux
import shared_guest


class SharedGuestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "split"
        self.shard = "diablo3_recomp.0.cpp"
        for variant, addr, imm, op in [("base", "823B0000", -16, "+"), ("update", "823B1000", 20, "-")]:
            folder = self.root / variant
            folder.mkdir()
            (folder / "sources.cmake").write_text("set(GENERATED_SOURCES\n"
                                                  "${CMAKE_CURRENT_LIST_DIR}/diablo3_recomp.0.cpp\n)\n")
            (folder / "diablo3_pch.h").write_text(f"#define REX_CODE_SIZE 0x{addr}ull\n")
            (folder / self.shard).write_text(f'''#include "diablo3_funcs.0.h"

DEFINE_REX_FUNC(sub_{addr}) {{
\t// b loc_{addr}
\tif (flag) goto loc_{addr};
\tctx.lr = 0x{addr};
\tctx.r1.s64 = {imm};
loc_{addr}:
\tREX_MUSTTAIL return sub_{addr[:-1]}4(ctx, base);
}}

DEFINE_REX_FUNC(sub_{addr[:-1]}4) {{
\tctx.r2.s64 = ctx.r1.s64 {op} 2;
}}
''')

    def test_binding_and_private_fallback(self):
        shared_guest.split(self.root, self.out)
        common = self.out / "common" / self.shard
        text = common.read_text()
        self.assertEqual(text.count("DEFINE_REX_FUNC("), 1)
        self.assertIn("ctx.lr = guest_pc[0];", text)
        self.assertIn("ctx.r1.s64 = guest_imm[0];", text)
        self.assertIn("REX_MUSTTAIL return bridge_sub_823B0004_sub_823B1004(", text)
        for variant, addr, imm in [("base", "823B0000", "-16"), ("update", "823B1000", "20")]:
            folder = self.out / variant
            aliases = (folder / "aliases.ld").read_text()
            self.assertIn(f"sub_{addr} = shared_sub_823B0000;", aliases)
            self.assertIn(f"bridge_sub_823B0004_sub_823B1004 = sub_{addr[:-1]}4;", aliases)
            operands = (folder / "operands.cpp").read_text()
            self.assertIn(f"\n0x{addr}\n", operands)
            self.assertIn(f"\n{imm}\n", operands)
            self.assertIn("guest_code_size = REX_CODE_SIZE", operands)
            private = (folder / self.shard).read_text()
            self.assertEqual(private.count("DEFINE_REX_FUNC("), 1)
            self.assertIn(f"DEFINE_REX_FUNC(sub_{addr[:-1]}4)", private)
        before = common.stat().st_mtime_ns
        shared_guest.split(self.root, self.out)
        self.assertEqual(common.stat().st_mtime_ns, before)

    def test_control_flow_and_literal_types(self):
        shape = shared_guest.normalize
        self.assertNotEqual(shape(b"goto loc_82000000; loc_82000000: loc_82000004:"),
                            shape(b"goto loc_82000004; loc_82000000: loc_82000004:"))
        self.assertNotEqual(shape(b"ctx.r3.s64 = -2147483648;")[0],
                            shape(b"ctx.r3.s64 = 1;")[0])

    def test_incompatible_config(self):
        with (self.root / "update/diablo3_pch.h").open("a") as header:
            header.write("#define REX_SHIM_HEAP 1\n")
        with self.assertRaisesRegex(ValueError, "incompatible"):
            shared_guest.split(self.root, self.out)

    def test_launch_selects_shared_build(self):
        args = argparse.Namespace(basic=True, shared_guest=True, game_dir=self.root, state_dir=self.out,
                                  title_update=None)
        (self.root / "update/Default.xex").touch()
        for title, variant in [(None, "base"), ("usa", "update")]:
            args.title_update = title
            cmd = run_linux.launch_command(args, [])
            self.assertEqual(Path(cmd[0]), rexglue_basic.SHARED_BUILD / variant / "diablo3")

    def test_normal_and_extras_share_pc_host_and_keep_basic_separate(self):
        args = argparse.Namespace(basic=False, shared_guest=True, plain=False,
                                  game_dir=self.root, state_dir=self.out)
        (self.root / "update/Default.xex").touch()
        self.out.mkdir()
        (self.out / "pc-settings.ini").write_text("render_scale=2\n")
        for title, variant in [(None, "base"), ("usa", "update")]:
            args.title_update = title
            args.extra_features = False
            normal = run_linux.launch_command(args, [])
            args.extra_features = True
            extra = run_linux.launch_command(args, [])
            self.assertEqual(Path(normal[0]), rexglue_basic.SHARED_BUILD / variant / "normal/diablo3")
            self.assertEqual(normal[0], extra[0])
            self.assertNotIn("--pc.extra_features=true", normal)
            self.assertIn("--pc.extra_features=true", extra)
            self.assertIn("--gpu.resolution_scale_x=2", extra)

    def test_hooks_stay_private_even_when_only_one_side_is_hooked(self):
        for variant, profile, address in [("base", "base", "823B0004"), ("update", "update-usa", "823B1004")]:
            file = self.root / variant / self.shard
            file.write_text(file.read_text().replace(f"sub_{address}", "D3_test")
                            .replace("ctx.r1.s64 - 2", "ctx.r1.s64 + 2"))
            functions = {"test": {"address": address, "hook": variant == "update"}}
            (self.root / f"{profile}.json").write_text(json.dumps({"functions": functions}))
        shared_guest.split(self.root, self.out, profiles=self.root)
        self.assertIn("return D3_test(ctx, base);", (self.out / "common" / self.shard).read_text())
        for variant, address in [("base", "823B0004"), ("update", "823B1004")]:
            self.assertIn("DEFINE_REX_FUNC(D3_test)", (self.out / variant / self.shard).read_text())
            script = (self.out / variant / "aliases.ld").read_text()
            self.assertNotIn("D3_test =", script)
            self.assertNotIn(f"sub_{address} = shared_", script)
        (self.root / "base.json").write_text('{"functions":{"missing":{"address":"823BDEAD","hook":true}}}')
        with self.assertRaisesRegex(ValueError, "missing PC hook"):
            shared_guest.split(self.root, self.out, profiles=self.root)

    def test_shared_plan_only_generates_before_joint_compile(self):
        from unittest.mock import patch
        import build_client

        with (patch.multiple(build_client, HOST="linux", WINDOWS=False, MACOS=False),
              patch.object(build_client, "base_ready", return_value=True),
              patch.object(build_client, "update_ready", return_value=True),
              patch.object(build_client, "missing_tools", return_value=[]),
              patch.object(build_client, "check_free_space"),
              patch.object(build_client, "sdk_installed", return_value=True),
              patch.object(build_client.shutil, "which", side_effect=lambda tool: tool),
              patch.object(build_client.game_bin, "stage") as publish,
              patch.object(build_client, "run") as run):
            for variants, targets in [
                    ([], ["pc_base", "pc_update"]),
                    (["--basic"], ["game_base", "game_update"]),
                    (["--variants", "base,update,base-plain,update-plain"],
                     ["pc_base", "pc_update", "game_base", "game_update"])]:
                run.reset_mock()
                publish.reset_mock()
                build_client.main(["--shared-guest", *variants])
                self.assertEqual(publish.call_count, len(targets))
                self.assertEqual(run.call_count, 4)
                command = run.call_args_list[-1].args
                self.assertEqual(list(command[command.index("--target") + 1:]), targets)
        one, two, configure, compile_both = run.call_args_list
        base, update = sorted([one, two], key=lambda cmd: "--title-update" in cmd.args)
        for command in [base, update]:
            for arg in ["--basic", "--codegen-only"]:
                self.assertIn(arg, command.args)
        self.assertNotIn("--title-update", base.args)
        self.assertIn("--title-update", update.args)
        self.assertIn(rexglue_basic.PROJECT / "shared", configure.args)
        self.assertIn(rexglue_basic.SHARED_BUILD, compile_both.args)

    def test_registration_requires_same_order_and_targets(self):
        folder = self.root / "base"
        (folder / "diablo3_init.cpp").write_text(
            "const PPCFuncMapping kPPCFuncMappings[] = {\n"
            "\t{ 0x823B0000, sub_823B0000 },\n\t{ 0x823B0004, __imp__test },\n"
            "\t{ 0, nullptr }\n};\n")
        signature = "void diablo3_RegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {\n"
        first = "  registrar->SetFunction(0x823B0000, sub_823B0000);\n"
        second = "  registrar->SetFunction(0x823B0004, __imp__test);\n"
        register = folder / "diablo3_register.cpp"
        register.write_text(signature + first + second + "}\n")
        shared_guest.check_registration(folder)
        for mismatch in [second + first, first, first + second.replace("__imp__test", "other")]:
            register.write_text(signature + mismatch + "}\n")
            with self.assertRaisesRegex(ValueError, "registration differs"):
                shared_guest.check_registration(folder)

    def test_normalization_preserves_names_and_operand_syntax(self):
        shape, args = shared_guest.normalize(
            b"__imp__sub_823B0000(ctx, base); ctx.lr = 0x823B0004; "
            b"ctx.r1.s64 = ctx.r1.s64 + -16; REX_LOAD_U32(ctx.r1.u32 + 24);")
        self.assertEqual(shape, b"__imp__sub_823B0000(ctx, base); ctx.lr = @pc@; "
                                b"ctx.r1.s64 = ctx.r1.s64 + @imm@; REX_LOAD_U32(ctx.r1.u32 + @imm@);")
        self.assertEqual(args, [b"0x823B0004", b"-16", b"24"])

    def test_codegen_failure_stops_shared_build(self):
        from unittest.mock import patch
        import build_client
        args = argparse.Namespace(jobs=1, variants=["base-plain", "update-plain"])
        with patch.object(build_client, "build_variant", side_effect=ValueError("codegen failed")):
            with self.assertRaisesRegex(ValueError, "codegen failed"):
                build_client.generate_shared(args)

    def test_parallel_split_matches_serial_output(self):
        parallel = self.root / "parallel"
        shared_guest.split(self.root, self.out)
        shared_guest.split(self.root, parallel, workers=2)

        def outputs(directory):
            return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*") if p.is_file()}

        self.assertEqual(outputs(self.out), outputs(parallel))

    def test_native_split_binds_both_variants(self):
        (self.root / "sources.cmake").write_text(
            "".join(f"  ${{CMAKE_CURRENT_LIST_DIR}}/{v}/{self.shard}\n" for v in ("base", "update")))
        for variant in ("base", "update"):
            folder = self.root / variant
            (folder / "diablo3_pch.h").rename(folder / "diablo3_image.h")
            shard = folder / self.shard
            text = shard.read_text().replace("sub_", variant + "_sub_")
            text = text.replace("REX_MUSTTAIL", f"{variant}_D3_test(ctx, base);\n\tREX_MUSTTAIL")
            shard.write_text(text + f"\nDEFINE_REX_FUNC({variant}_D3_test) {{\n}}\n")
        with patch.object(shared_guest.sys, "platform", "linux"):
            shared_guest.split(self.root, self.out, native=True)
            cross = self.out / "cross"
            shared_guest.split(self.root, cross, native=True, target_system="Windows")
            self.assertFalse((cross / "aliases.ld").exists())
        with patch.object(shared_guest.sys, "platform", "win32"):
            shared_guest.split(self.root, self.out, native=True)
        self.assertEqual((cross / "aliases.rsp").read_bytes(), (self.out / "aliases.rsp").read_bytes())
        self.assertEqual((self.out / "aliases.rsp").read_text().splitlines(), [
            "/alternatename:base_sub_823B0000=shared_base_sub_823B0000",
            "/alternatename:update_sub_823B1000=shared_base_sub_823B0000",
        ])
        with patch.object(shared_guest.sys, "platform", "darwin"):
            shared_guest.split(self.root, self.out, native=True)
        self.assertEqual((self.out / "aliases.list").read_text().splitlines(), [
            "_shared_base_sub_823B0000 _base_sub_823B0000",
            "_shared_base_sub_823B0000 _update_sub_823B1000",
        ])
        common = (self.out / "common" / self.shard).read_text()
        self.assertIn("ctx.lr = d3_guest->pc[0];", common)
        self.assertIn("ctx.r1.s64 = d3_guest->imm[0];", common)
        self.assertIn("REX_MUSTTAIL return d3_guest->calls[1](ctx, base);", common)
        self.assertNotIn("D3_test", common)
        aliases = (self.out / "aliases.ld").read_text()
        for variant, addr in [("base", "823B0000"), ("update", "823B1000")]:
            self.assertIn(f"{variant}_sub_{addr} = shared_base_sub_823B0000;", aliases)
            folder = self.out / variant
            self.assertIn(f"DEFINE_REX_FUNC({variant}_D3_test)", (folder / self.shard).read_text())
            operands = (folder / "operands.cpp").read_text()
            self.assertIn(f"{variant}_D3_test,\n{variant}_sub_{addr[:-1]}4", operands)
            self.assertIn(f"0x{addr}", operands)
