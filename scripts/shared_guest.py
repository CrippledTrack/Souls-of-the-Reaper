"""Split stock 0.16 guest output into one common object set and two private sets."""
from collections import defaultdict, deque
from contextlib import nullcontext
from functools import partial
from multiprocessing import get_context
from pathlib import Path
import json
import os
import re
import sys

START = b'DEFINE_REX_FUNC('
SUB = re.compile(rb'sub_[0-9A-F]{8}')
SIZE = re.compile(rb'^#define REX_CODE_SIZE 0x[0-9A-F]+ull$', re.M)
COMMENT = re.compile(rb'\t// [^\n]*\n')
# Only lift runtime expressions. Hex return PCs are unsigned, decimal operands
# are signed. Keep the expression and every other byte of the C++ intact.
TOKEN = re.compile(rb'(?:loc|sub)_[0-9A-F]{8}\b|(ctx\.lr = )(0x8[23][0-9A-F]{6})(?=;)|'
                   rb'(\.s64 [=+] )(-?\d+)(?=;)|(\.u32 \+ )(-?\d+)(?=[,)])')
NATIVE_SUB = re.compile(rb'(?:base|update)_sub_[0-9A-F]{8}')
NATIVE_TOKEN = re.compile(rb'(?:base|update)_\w+(?=\(ctx, base\))|' + TOKEN.pattern)
SLOT = re.compile(rb'@(call|pc|imm)@')


def normalize(body, native=False):
    labels, values = {}, []

    def replace(match):
        if match.lastindex:
            prefix, value = match[match.lastindex - 1], match[match.lastindex]
        else:
            # Keep the left word boundary without scanning every byte for it.
            previous = clean[match.start() - 1:match.start()]
            if previous.isalnum() or previous == b'_':
                return match[0]
            prefix, value = b'', match[0]
        if value.startswith(b'loc_'):
            return labels.setdefault(value, b'loc_%d' % len(labels))
        if value.startswith((b'sub_', b'base_', b'update_')):
            kind = b'call'
        elif value.startswith(b'0x'):
            kind = b'pc'
        elif -2147483647 <= int(value) <= 2147483647:
            kind = b'imm'
        else:
            return match[0]
        values.append(value)
        return prefix + b'@' + kind + b'@'

    clean = COMMENT.sub(b'', body)
    if SLOT.search(clean) or re.search(rb'\bloc_\d{1,7}\b', clean):
        raise ValueError('reserved placeholder in generated source')
    return (NATIVE_TOKEN if native else TOKEN).sub(replace, clean), values


def parse_shard(path, native=False):
    anonymous = NATIVE_SUB if native else SUB
    header, *functions = path.read_bytes().replace(b'\r\n', b'\n').split(START)
    if not functions or not re.fullmatch(rb'#include "diablo3_funcs\.\d+\.h"\s*', header):
        raise ValueError(f'unexpected shard format in {path}')
    parsed = []
    for func in functions:
        name, body = func.split(b') {', 1)
        if not body.rstrip().endswith(b'}'):
            raise ValueError(f'invalid function {name} in {path}')
        parsed.append((name, body, normalize(body, native) if anonymous.fullmatch(name) else None))
    return path.name, header, parsed


def read(folder, mapper=map, native=False):
    bodies, shards, normalized = {}, {}, {}
    # Use the same list as CMake even if an older run left extra shards.
    manifest = ((folder.parent if native else folder) / 'sources.cmake').read_bytes()
    prefix = b'/' + folder.name.encode() if native else b''
    files = re.findall(prefix + rb'/(diablo3_recomp\.\d+\.cpp)\s*$', manifest, re.M)
    paths = [folder / filename.decode('ascii') for filename in sorted(files)]
    for filename, header, functions in mapper(partial(parse_shard, native=native), paths):
        names = []
        for name, body, parsed in functions:
            if name in bodies:
                raise ValueError(f'duplicate function {name} in {filename}')
            bodies[name] = body
            if parsed is not None:
                normalized[name] = parsed
            names.append(name)
        shards[filename] = header, names
    if not bodies:
        raise ValueError(f'no generated functions in {folder}')
    return bodies, shards, normalized


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def check_registration(folder, native=False):
    """The compact registrar must replay the SDK calls in exactly the same order."""
    init = (folder / 'diablo3_init.cpp').read_bytes().replace(b'\r\n', b'\n')
    register = (folder / 'diablo3_register.cpp').read_bytes().replace(b'\r\n', b'\n')
    prefix = folder.name.encode() + b'_' if native else b''
    _, start, entries = init.partition(b'const PPCFuncMapping %skPPCFuncMappings[] = {\n' % prefix)
    entries, end, _ = entries.partition(b'\t{ 0, nullptr }\n};')
    _, signature, body = register.partition(
        b'void diablo3_%sRegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {' % prefix)
    # Translate only recognized rows. Any other SDK output must fail closed.
    expected = re.sub(rb'^\t\{ (0x[0-9A-F]+), (\w+) \},$',
                      rb'  registrar->SetFunction(\1, \2);', entries, flags=re.M)
    if not (start and end and entries and signature and body.strip() == (expected + b'}').strip()):
        raise ValueError(f'{folder}: SDK registration differs from function mappings')


def hook_symbols(profile):
    functions = json.loads(profile.read_text())['functions']
    return {b'D3_' + name.encode('ascii') for name, entry in functions.items() if entry['hook']}


def split(root, out, workers=1, profiles=None, native=False, target_system=None):
    configs = []
    header = 'diablo3_image.h' if native else 'diablo3_pch.h'
    for variant in ('base', 'update'):
        pch = (root / variant / header).read_bytes().replace(b'\r\n', b'\n')
        if native:
            pch = pch.replace(variant.encode() + b'_kPPC', b'kPPC')
        config, count = SIZE.subn(b'', pch)
        if count != 1 or (configs and config != configs[0]):
            raise ValueError('incompatible RexGlue guest configurations')
        configs.append(config)

    # Retain operands for binding, avoiding a second scan of both titles.
    # Ordered imap keeps pair selection and table numbering deterministic.
    # Spawn needs no fork server and works in restricted Linux build environments.
    with (get_context('spawn').Pool(workers) if workers > 1 else nullcontext()) as pool:
        mapper = pool.imap if pool else map
        base, shards, first = read(root / 'base', mapper, native)
        update, other, second = read(root / 'update', mapper, native)
    candidates = defaultdict(deque)
    for name in sorted(first):
        candidates[first[name][0]].append(name)
    pairs = {}
    for name in sorted(second):
        matches = candidates.get(second[name][0])
        if matches:
            pairs[matches.popleft()] = name
    del candidates
    if profiles is not None:
        # Preserve the weak SDK entry points and strong __imp__ originals.
        # Calls from common code then use per-title bridges to the hookable
        # symbols, even when both titles have identical implementations.
        left = hook_symbols(profiles / 'base.json')
        right = hook_symbols(profiles / 'update-usa.json')
        missing = (left - base.keys()) | (right - update.keys())
        if missing:
            raise ValueError(f'missing PC hook targets: {sorted(missing)}')
        # parse_shard only pairs anonymous sub_ symbols, so named hooks stay private.
    if not pairs:
        raise ValueError('no shared functions found')

    # Separate executables resolve divergent calls at link time. A native
    # executable must instead select those targets when the title attaches.
    aliases = [(a, b, b'shared_' + a) for a, b in pairs.items()]
    bridges = {}
    tables = {b'pc': {}, b'imm': {}}
    if native:
        preamble = b"""#include "native_tables.h"
#undef REX_CODE_SIZE
#define REX_CODE_SIZE (d3_guest->code_size)
"""
    else:
        preamble = b"""#undef REX_CODE_SIZE
extern const unsigned long long guest_code_size;
#define REX_CODE_SIZE guest_code_size
extern const unsigned guest_pc[];
extern const int guest_imm[];
"""

    def merge(a, b, calls):
        shape, left = first.pop(a)
        right_shape, right = second.pop(b)
        if shape != right_shape or len(left) != len(right):
            raise ValueError('inconsistent guest match')
        operands = iter(zip(left, right))

        def bind(match):
            x, y = next(operands)
            kind = match[1]
            if kind == b'call':
                if pairs.get(x) == y:
                    symbol = b'shared_' + x
                elif native:
                    index = bridges.setdefault((x, y), len(bridges))
                    return b'd3_guest->calls[%d]' % index
                else:
                    symbol = bridges.setdefault((x, y), b'bridge_' + x + b'_' + y)
                calls.add(symbol)
                return symbol
            if x == y:
                return x
            table = tables[kind]
            index = table.setdefault((x, y), len(table))
            if native:
                return b'd3_guest->%s[%d]' % (kind, index)
            return b'guest_%s[%d]' % (kind, index)

        return SLOT.sub(bind, shape)

    for path, (header, names) in shards.items():
        calls, functions = set(), []
        for name in names:
            if name in pairs:
                functions.append(START + b'shared_' + name + b') {' + merge(name, pairs[name], calls))
        decls = [b'DECLARE_REX_FUNC(%s);\n' % name for name in sorted(calls)]
        write(out / 'common' / path, header + preamble + b''.join(decls + functions))

    if native:
        # Apple's -alias_list takes the implementation first and uses Mach-O
        # external symbol names. ELF lld takes a linker script instead.
        # CMake knows the target even when Python runs on a different host.
        if target_system is None:
            target_system = {'darwin': 'Darwin', 'win32': 'Windows'}.get(sys.platform, 'Linux')
        if target_system == 'Darwin':
            write(out / 'aliases.list', b''.join(b'_%s _%s\n_%s _%s\n' % (dest, a, dest, b)
                                                for a, b, dest in aliases))
        elif target_system == 'Windows':
            # Keep the COFF aliases in a response file to avoid the command line limit.
            write(out / 'aliases.rsp', b''.join(b'/alternatename:%s=%s\n/alternatename:%s=%s\n'
                                               % (a, dest, b, dest) for a, b, dest in aliases))
        else:
            write(out / 'aliases.ld', b''.join(b'%s = %s;\n%s = %s;\n' % (a, dest, b, dest)
                                              for a, b, dest in aliases))

    for i, (variant, bodies, groups, used) in enumerate([
            ('base', base, shards, set(pairs)), ('update', update, other, set(pairs.values()))]):
        folder = out / variant
        for path, (header, names) in groups.items():
            write(folder / path, header + b''.join(START + n + b') {' + bodies[n] for n in names if n not in used))
        if native:
            data = b'#include "native_tables.h"\n#include "diablo3_image.h"\n'
            targets = [pair[i] for pair in bridges]
            data += b''.join(b'REX_EXTERN(%s);\n' % name for name in sorted(set(targets)))
            data += b'static PPCFunc* const guest_calls[] = {\n%s\n};\n' % (b',\n'.join(targets) or b'nullptr')
        else:
            script = [p[i] + b' = ' + p[2] + b';\n' for p in aliases]
            script.extend(symbol + b' = ' + targets[i] + b';\n' for targets, symbol in bridges.items())
            write(folder / 'aliases.ld', b''.join(script))
            data = b'#include "diablo3_pch.h"\nextern const unsigned long long guest_code_size = REX_CODE_SIZE;\n'
        for kind, typ in [(b'pc', b'unsigned'), (b'imm', b'int')]:
            values = b',\n'.join(p[i] for p in tables[kind]) or b'0'
            linkage = b'static' if native else b'extern'
            data += b'%s const %s guest_%s[] = {\n%s\n};\n' % (linkage, typ, kind, values)
        if native:
            data += (b'const NativeTables %s_tables = {guest_pc, guest_imm, guest_calls, REX_CODE_SIZE};\n'
                     % variant.encode())
        write(folder / 'operands.cpp', data)
        total = sum(body.count(b'\t// ') for body in bodies.values())
        shared = sum(bodies[n].count(b'\t// ') for n in used)
        print(f'{variant}: {len(used)}/{len(bodies)} functions shared, {shared}/{total} PPC instructions', flush=True)


if __name__ == '__main__':
    root = Path(sys.argv[1])
    if sys.argv[2] == "--check-registration":
        check_registration(root)
        sys.exit(0)
    native = sys.argv[3] == "--native"
    for variant in ('base', 'update'):
        check_registration(root / variant, native)
    # Leave room for the two init compilations, the host and the parent.
    jobs = int(os.environ.get('SOULS_BUILD_JOBS', '1'))
    split(root, Path(sys.argv[2]), max(1, min(jobs - 4, 8)),
          None if native else Path(sys.argv[3]), native=native,
          target_system=sys.argv[4] if native and len(sys.argv) > 4 else None)
