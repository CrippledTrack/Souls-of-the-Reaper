#!/usr/bin/env python3
"""Run the SDK's DXBC compiler with Wine's default Z: mapping."""
import os
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
prefix = root / 'port/out/wine-fxc'
_PATH_PREFIXES = ('/Fo', '/Fh', '/Fe', '/I', '/Fd', '-Fo', '-Fh', '-Fe', '-I', '-Fd')


def _to_wine_path(path):
    return 'Z:' + str(path).replace('/', '\\')


def translate_arg(arg):
    for flag in _PATH_PREFIXES:
        if arg.startswith(flag) and len(arg) > len(flag):
            rest = arg[len(flag):]
            if rest.startswith('/'):
                return flag + _to_wine_path(rest)
            if Path(rest).exists():
                return flag + _to_wine_path(Path(rest).resolve())
            return arg
    if arg.startswith('/'):
        # POSIX absolute path (has another slash or exists on disk), not a /Flag switch.
        if '/' in arg[1:] or Path(arg).exists():
            return _to_wine_path(arg)
        return arg
    if Path(arg).exists():
        return _to_wine_path(Path(arg).resolve())
    return arg


def main(argv=None):
    fxc = os.environ.get('SOTR_FXC')
    if not fxc:
        raise SystemExit('Missing SOTR_FXC environment variable')
    args = [translate_arg(arg) for arg in (sys.argv[1:] if argv is None else argv)]
    os.environ.update(WINEPREFIX=str(prefix), WINEDEBUG="-all", WINEDLLOVERRIDES="d3dcompiler_47=n;mscoree,mshtml=")
    os.execvp('wine', ['wine', fxc, *args])


if __name__ == '__main__':
    main()
