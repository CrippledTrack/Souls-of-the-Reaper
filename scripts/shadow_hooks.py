"""Link Shadow hooks into already compiled shared guest objects (Linux/ELF)."""
import re
import subprocess
import sys
from pathlib import Path


def redirect(aliases, hooks, native):
    # The splitter binds both the registration tables and private calls via
    # aliases. Common-to-common calls go straight to the weak shared symbol.
    # Override that too, and let each hook call the strong SDK original.
    script = []
    routes = {}
    for line in aliases.splitlines(keepends=True):
        name, _, target = line.rstrip(";\n").partition(" = ")
        if name not in hooks:
            script.append(line)
            continue
        if not target.startswith("shared_"):
            raise ValueError(f"Unexpected guest alias for {name}: {target}")
        script.append(f"__imp__{name} = __imp__{target};\n")
        variant = name.split("_", 1)[0]
        routes.setdefault(target, {})[variant] = name

    code = ['#include "native_tables.h"\n' if native else '#include "diablo3_pch.h"\n']
    for target, names in routes.items():
        original = "__imp__" + target
        code.append(f"REX_EXTERN({original});\n")
        for name in names.values():
            code.append(f"REX_EXTERN({name});\n")
        if native:
            # A normalized body may have matched an unhooked function in
            # the other image. In that case retain the original behavior.
            base = names.get("base", original)
            update = names.get("update", original)
            callee = f"(d3_guest == &base_tables ? {base} : {update})"
        else:
            callee = names["sub"]
        code.append(f'extern "C" void {target}(PPCContext& ctx, u8* base) {{ {callee}(ctx, base); }}\n')
    return "".join(script), "".join(code)


if __name__ == "__main__":
    source, output, mode, nm, *objects = sys.argv[1:]
    # Read the actual overrides, including the optional tracing range, so
    # there is no second address list to synchronize with the C++ hooks.
    symbols = subprocess.check_output([nm, "-g", "--defined-only", *objects], text=True)
    hooks = set(re.findall(r" T ((?:base_|update_)?sub_[0-9A-F]{8})$", symbols, re.M))
    if not hooks:
        raise ValueError("No Shadow guest hooks found")
    script, code = redirect(Path(source).read_text(), hooks, mode == "native")
    Path(output + ".ld").write_text(script)
    Path(output + ".cpp").write_text(code)
