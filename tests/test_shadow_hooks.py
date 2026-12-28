"""Shared guest calls must reach the correct hook and retain the SDK original."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from shadow_hooks import redirect


class ShadowHookTests(unittest.TestCase):
    def test_native_coff_and_mach_o_hooks_keep_originals(self):
        for link, expected in [
            ("_shared_base_sub_11111111 _update_sub_22222222",
             "___imp__shared_base_sub_11111111 ___imp__update_sub_22222222"),
            ("/alternatename:update_sub_22222222=shared_base_sub_11111111",
             "/alternatename:__imp__update_sub_22222222=__imp__shared_base_sub_11111111"),
        ]:
            script, code = redirect(link + "\n", {"update_sub_22222222"}, True)
            self.assertEqual(script, expected + "\n")
            self.assertIn("? __imp__shared_base_sub_11111111 : update_sub_22222222", code)

    def test_native_direct_calls_select_the_attached_image(self):
        aliases = ("base_sub_11111111 = shared_base_sub_11111111;\n"
                   "update_sub_22222222 = shared_base_sub_11111111;\n")
        script, code = redirect(aliases, {"base_sub_11111111", "update_sub_22222222"}, True)
        self.assertEqual(script, "__imp__base_sub_11111111 = __imp__shared_base_sub_11111111;\n"
                                 "__imp__update_sub_22222222 = __imp__shared_base_sub_11111111;\n")
        self.assertIn("d3_guest == &base_tables ? base_sub_11111111 : update_sub_22222222", code)
        self.assertEqual(code.count('extern "C" void shared_'), 1)

    def test_one_sided_match_calls_original_on_other_image(self):
        aliases = ("base_sub_11111111 = shared_base_sub_11111111;\n"
                   "update_sub_22222222 = shared_base_sub_11111111;\n")
        script, code = redirect(aliases, {"update_sub_22222222"}, True)
        self.assertIn("base_sub_11111111 = shared_base_sub_11111111;", script)
        self.assertIn("? __imp__shared_base_sub_11111111 : update_sub_22222222", code)

    def test_separate_host_preserves_bridges_and_unrelated_aliases(self):
        rest = ("sub_33333333 = shared_sub_44444444;\n"
                "bridge_sub_11111111_sub_22222222 = sub_22222222;\n")
        script, code = redirect("sub_22222222 = shared_sub_11111111;\n" + rest,
                                {"sub_22222222"}, False)
        self.assertEqual(script, "__imp__sub_22222222 = __imp__shared_sub_11111111;\n" + rest)
        self.assertIn("{ sub_22222222(ctx, base); }", code)
        self.assertNotIn("d3_guest", code)
