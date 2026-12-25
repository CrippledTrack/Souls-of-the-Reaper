"""Split stock 0.15 guest output into one common object set and two private sets."""
from collections import defaultdict, deque
from contextlib import nullcontext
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
SLOT = re.compile(rb'@(call|pc|imm)@')


def normalize(body):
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
        if value.startswith(b'sub_'):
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
    return TOKEN.sub(replace, clean), values


def parse_shard(path):
    header, *functions = path.read_bytes().split(START)
    if not functions or not re.fullmatch(rb'#include "diablo3_funcs\.\d+\.h"\s*', header):
        raise ValueError(f'unexpected shard format in {path}')
    parsed = []
    for func in functions:
        name, body = func.split(b') {', 1)
        if not body.rstrip().endswith(b'}'):
            raise ValueError(f'invalid function {name} in {path}')
        parsed.append((name, body, normalize(body) if SUB.fullmatch(name) else None))
    return path.name, header, parsed


def read(folder, mapper=map):
    bodies, shards, normalized = {}, {}, {}
    # Use the same list as CMake even if an older run left extra shards.
    manifest = (folder / 'sources.cmake').read_bytes()
    files = re.findall(rb'/(diablo3_recomp\.\d+\.cpp)\s*$', manifest, re.M)
    paths = [folder / filename.decode('ascii') for filename in sorted(files)]
    for filename, header, functions in mapper(parse_shard, paths):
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


def check_registration(folder):
    """The compact registrar must replay the SDK calls in exactly the same order."""
    init = (folder / 'diablo3_init.cpp').read_bytes()
    register = (folder / 'diablo3_register.cpp').read_bytes()
    _, start, entries = init.partition(b'const PPCFuncMapping kPPCFuncMappings[] = {\n')
    entries, end, _ = entries.partition(b'\t{ 0, nullptr }\n};')
    _, signature, body = register.partition(
        b'void diablo3_RegisterFunctions(rex::kernel::IFunctionRegistrar* registrar) {')
    # Translate only recognized rows. Any other SDK output must fail closed.
    expected = re.sub(rb'^\t\{ (0x[0-9A-F]+), (\w+) \},$',
                      rb'  registrar->SetFunction(\1, \2);', entries, flags=re.M)
    if not (start and end and entries and signature and body.strip() == (expected + b'}').strip()):
        raise ValueError(f'{folder}: SDK registration differs from function mappings')


def hook_symbols(profile):
    functions = json.loads(profile.read_text())['functions']
    return {b'sub_' + entry['address'].upper().encode('ascii')
            for entry in functions.values() if entry['hook']}


def split(root, out, workers=1, profiles=None):
    configs = []
    for variant in ('base', 'update'):
        pch = (root / variant / 'diablo3_pch.h').read_bytes()
        config, count = SIZE.subn(b'', pch)
        if count != 1 or (configs and config != configs[0]):
            raise ValueError('incompatible RexGlue guest configurations')
        configs.append(config)

    # Retain operands for binding, avoiding a second scan of both titles.
    # Ordered imap keeps pair selection and table numbering deterministic.
    # Spawn needs no fork server and works in restricted Linux build environments.
    with (get_context('spawn').Pool(workers) if workers > 1 else nullcontext()) as pool:
        mapper = pool.imap if pool else map
        base, shards, first = read(root / 'base', mapper)
        update, other, second = read(root / 'update', mapper)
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
        pairs = {a: b for a, b in pairs.items() if a not in left and b not in right}
    if not pairs:
        raise ValueError('no shared functions found')

    # Link each original symbol to its common definition. Divergent callees
    # get a link-time alias per pair, keeping even musttail calls direct.
    aliases = [(a, b, b'shared_' + a) for a, b in pairs.items()]
    bridges = {}
    tables = {b'pc': {}, b'imm': {}}
    preamble = b"""#undef REX_CODE_SIZE
extern const unsigned long long guest_code_size;
#define REX_CODE_SIZE guest_code_size
extern const unsigned guest_pc[];
extern const int guest_imm[];
"""

    def merge(a, b, calls):
        shape, left = first.pop(a)
        right_shape, right = second.pop(b)
        if shape != right_shape:
            raise ValueError('inconsistent guest match')
        operands = iter(zip(left, right, strict=True))

        def bind(match):
            x, y = next(operands)
            kind = match[1]
            if kind == b'call':
                if pairs.get(x) == y:
                    symbol = b'shared_' + x
                else:
                    symbol = bridges.setdefault((x, y), b'bridge_' + x + b'_' + y)
                calls.add(symbol)
                return symbol
            if x == y:
                return x
            table = tables[kind]
            index = table.setdefault((x, y), len(table))
            return b'guest_%s[%d]' % (kind, index)

        return SLOT.sub(bind, shape)

    for path, (header, names) in shards.items():
        calls, functions = set(), []
        for name in names:
            if name in pairs:
                functions.append(START + b'shared_' + name + b') {' + merge(name, pairs[name], calls))
        decls = [b'DECLARE_REX_FUNC(%s);\n' % name for name in sorted(calls)]
        write(out / 'common' / path, header + preamble + b''.join(decls + functions))

    for i, (variant, bodies, groups, used) in enumerate([
            ('base', base, shards, set(pairs)), ('update', update, other, set(pairs.values()))]):
        folder = out / variant
        for path, (header, names) in groups.items():
            write(folder / path, header + b''.join(START + n + b') {' + bodies[n] for n in names if n not in used))
        script = [p[i] + b' = ' + p[2] + b';\n' for p in aliases]
        script.extend(symbol + b' = ' + targets[i] + b';\n' for targets, symbol in bridges.items())
        write(folder / 'aliases.ld', b''.join(script))
        data = b'#include "diablo3_pch.h"\nextern const unsigned long long guest_code_size = REX_CODE_SIZE;\n'
        for kind, typ in [(b'pc', b'unsigned'), (b'imm', b'int')]:
            values = b',\n'.join(p[i] for p in tables[kind]) or b'0'
            data += b'extern const %s guest_%s[] = {\n%s\n};\n' % (typ, kind, values)
        write(folder / 'operands.cpp', data)
        total = sum(body.count(b'\t// ') for body in bodies.values())
        shared = sum(bodies[n].count(b'\t// ') for n in used)
        print(f'{variant}: {len(used)}/{len(bodies)} functions shared, {shared}/{total} PPC instructions', flush=True)


if __name__ == '__main__':
    root = Path(sys.argv[1])
    for variant in ('base', 'update'):
        check_registration(root / variant)
    # Leave room for the two init compilations, the host and the parent.
    jobs = int(os.environ.get('SOULS_BUILD_JOBS', '1'))
    split(root, Path(sys.argv[2]), max(1, min(jobs - 4, 8)), Path(sys.argv[3]))
