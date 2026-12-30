"""Prepare pinned, clean submodules and apply project patches only in build workspaces."""
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import sdk_patches


def lock(root, submodule, fallback):
    # The JSON also supports source archives and the launcher's offline fallback.
    pinned = json.loads(fallback.read_text())
    if (root / ".git").exists():
        entry = subprocess.check_output(
            ["git", "-C", root, "ls-files", "--stage", "--", submodule], text=True
        ).split()
        if len(entry) != 4 or entry[0] != "160000" or entry[2] != "0":
            raise ValueError(f"Missing or conflicted Git submodule entry for {submodule}")
        pinned["commit"] = entry[1]
    return pinned


def prepare(root, submodule, source, pinned, run, *, tags=False):
    # Never reset or clean a developer's checkout, including nested dependencies.
    if (source / ".git").exists():
        if subprocess.check_output(["git", "-C", source, "status", "--porcelain",
                                    "--ignore-submodules=none"]):
            raise ValueError(f"Local changes in {source}. Save them before building {submodule}.")
    if source == root / submodule and (root / ".git").exists():
        # Fully initialized clones can build offline with read-only Git metadata.
        if (source / ".git").exists():
            revisions = subprocess.check_output(
                ["git", "-C", root, "submodule", "status", "--recursive", "--", submodule],
                text=True).splitlines()
            if (revisions and revisions[0].startswith(" " + pinned["commit"] + " ")
                    and all(line.startswith(" ") for line in revisions)):
                return
        run("git", "-C", root, "submodule", "update", "--init", "--checkout", "--", submodule)
        if subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"],
                                   text=True).strip() != pinned["commit"]:
            raise ValueError(f"{source} does not match the pinned revision")
        update = ["git", "-C", source, "submodule", "update", "--init", "--recursive",
                  "--checkout", "--jobs", sdk_patches.SUBMODULE_JOBS]
        try:
            run(*update, "--depth", 1)
        except subprocess.CalledProcessError:
            run(*update)
    else:
        # An alternate checkout or an archive without a parent Git index.
        sdk_patches.checkout_pinned(source, pinned["repository"], pinned["commit"], run, tags=tags)


def identity(pinned, patch_dir):
    patches = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
               for path in sorted(patch_dir.glob("*.patch"))}
    return {**pinned, "patches": patches}


def stage(source, workspace, patch_dir, patches):
    """Apply the ordered series to tracked files only, including nested dependencies."""
    workspace.mkdir(parents=True, exist_ok=True)
    staged = workspace / "source"
    files = subprocess.check_output(["git", "-C", source, "ls-files", "--recurse-submodules", "-z"])
    with tempfile.TemporaryDirectory(dir=workspace) as tmp:
        tree = Path(tmp) / "new"
        for name in os.fsdecode(files).split("\0"):
            if name:
                dest = tree / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source / name, dest, follow_symlinks=False)
        for name, digest in patches.items():
            data = (patch_dir / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Patch changed during build: {name}")
            # Never discover the parent repository and silently skip paths outside the cwd.
            result = subprocess.run(["git", "apply", "--no-index", "-"], input=data, cwd=tree,
                                    env={**os.environ, "GIT_CEILING_DIRECTORIES": tmp},
                                    stderr=subprocess.PIPE)
            if result.returncode:
                raise ValueError(f"Cannot apply {name}: {os.fsdecode(result.stderr)}")
        backup = None
        if staged.exists():
            # Preserve Ninja's incremental build for files unaffected by patch edits.
            for path in tree.rglob("*"):
                old = staged / path.relative_to(tree)
                if (not path.is_symlink() and path.is_file() and not old.is_symlink()
                        and old.is_file() and filecmp.cmp(path, old, shallow=False)):
                    stat = old.stat()
                    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            backup = Path(tmp) / "old"
            staged.rename(backup)
        try:
            tree.rename(staged)
        except BaseException:
            if backup and backup.exists() and not staged.exists():
                backup.rename(staged)
            raise
    return staged
