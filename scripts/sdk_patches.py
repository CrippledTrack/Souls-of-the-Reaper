"""Pinned checkouts for standalone source archives and SDK installation stamps."""
import os
import shutil
import stat
import subprocess
import sys

STAMP = ".sotr-sdk.json"
# Submodules fetched at once by checkout_pinned.
SUBMODULE_JOBS = 8


def clear_stamp(prefix):
    """Forget which SDK an install was built from, before replacing its files."""
    (prefix / STAMP).unlink(missing_ok=True)


def remove_tree(path):
    """shutil.rmtree that also removes read-only files (git marks its objects read-only on Windows)."""
    def retry(function, name, *_):
        os.chmod(name, stat.S_IWRITE)
        function(name)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


def checkout_pinned(source, repository, commit, run, *, tags=False):
    """Make `source` a checkout of `commit`, whatever state an earlier run left it in.

    - No checkout yet: clone into `<source>.partial` and rename it when complete, so
      a clone that is killed part way never leaves a broken checkout behind.
    - Checkout at another commit (the pin moved): fetch the commit and switch to it.
    - `tags`: fetch the repository's tags along with a new commit. The SDK names its
      version after the nearest tag, so a pin moved onto a release needs that tag.

    Local changes are never discarded to prepare a patch.
    """
    if not (source / ".git").exists():
        if source.exists() and any(source.iterdir()):
            raise ValueError(f"{source} exists but is not a git checkout; move it aside and run again.")
        partial = source.with_name(source.name + ".partial")
        if partial.exists():
            remove_tree(partial)
        run("git", "clone", "--no-checkout", repository, partial)
        if source.exists():
            source.rmdir()
        partial.rename(source)

    def present():
        return subprocess.run(["git", "-C", str(source), "cat-file", "-e", f"{commit}^{{commit}}"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not present():
        tag_option = "--tags" if tags else "--no-tags"
        try:
            run("git", "-C", source, "fetch", tag_option, repository, commit)
        except subprocess.CalledProcessError:
            # Servers that refuse fetching a bare commit id still serve the branches that contain it.
            run("git", "-C", source, "fetch", tag_option, repository,
                "+refs/heads/*:refs/remotes/origin/*")
    run("git", "-C", source, "checkout", "--detach", commit)
    actual = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if actual != commit:
        raise ValueError(f"{source} is at {actual}; expected {commit}")
    update = ["git", "-C", source, "submodule", "update", "--init", "--recursive"]
    try:
        # Only the pinned commit of each submodule is needed, so fetch just those, several
        # at a time: about half the time and a seventh of the download of full histories.
        run(*update, "--depth", "1", "--jobs", SUBMODULE_JOBS)
    except subprocess.CalledProcessError:
        # A server that does not serve a bare commit id needs the full history.
        run(*update)
