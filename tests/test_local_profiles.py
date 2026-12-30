"""Exercise the patched Linux XAM with isolated saves after building the SDK."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "port/out/sdk-016-patched"
INCLUDE = ROOT / "tools/rex016-install/include"


class LocalProfiles(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux" and shutil.which("clang++"), "Linux SDK fixture")
    def test_profile_ownership(self):
        header = SDK / "source/src/xam/local_profile.h"
        lib = next((SDK / "build/out").glob("linux-*/librexcodegen.a"), None)
        if not header.exists() or not lib or not INCLUDE.is_dir():
            self.skipTest("build the patched SDK first")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            user = work / "user"
            user.mkdir()
            # Loading the game is optional. A title is needed only for the title settings API.
            xex = ROOT / "game/Default.xex"
            if xex.is_file():
                (user / xex.name).symlink_to(xex)
            for module in lib.parent.glob("*.so*"):
                (work / module.name).symlink_to(module)
            exe = work / "profile-test"
            # Match the native Linux SDK's guest address translation on large-page hosts.
            offset_in_code = int(os.sysconf("SC_PAGE_SIZE") > 4096)
            subprocess.run([
                "clang++", "-std=c++23", f"-DREX_PHYSICAL_OFFSET_IN_CODE={offset_in_code}", "-I", INCLUDE,
                "-I", SDK / "source/src", Path(__file__).with_name("local_profiles.cpp").resolve(),
                "-L", lib.parent, "-lrexcodegen", "-lrexshadergen", "-lrexxenos", "-lrexapp",
                "-lrexkernel", "-lrexppc", "-ldisasm", "-lxxhash", "-lrexbase", "-lrexxam",
                "-Wl,-rpath,$ORIGIN", "-o", exe,
            ], cwd=work, check=True)

            def run(xuid, name, license_mask, mode="create", **variables):
                env = {k: v for k, v in os.environ.items() if not k.startswith("SOTR_")}
                env.update(variables)
                result = subprocess.run([exe, user, xuid, name, str(license_mask), mode], cwd=work,
                                        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertTrue((user / xuid / "394F07D4/00000001/d3save").is_dir())

            # All profiles use the same container name under one root. Distinct
            # license masks let us detect opening another owner's header.
            first, second = "B13EBABE12345678", "B13EBABE87654321"
            run(first, "Étoile", 5, SOTR_PROFILE=first, SOTR_USERNAME="Étoile")
            run(second, "Other", 7, SOTR_PROFILE=second, SOTR_USERNAME="Other")
            run(first, "Renamed", 5, "open", SOTR_PROFILE=first, SOTR_USERNAME="Renamed")
            run(second, "abcdefghijklmn", 7, "open", SOTR_PROFILE=second, SOTR_USERNAME="abcdefghijklmné")
            run("B13EBABEBABEBABE", "User", 9)
            run("B13EBABEBABEBAC6", "User2", 11, SOTR_SYSTEMLINK_INSTANCE="2")


if __name__ == "__main__":
    unittest.main()
