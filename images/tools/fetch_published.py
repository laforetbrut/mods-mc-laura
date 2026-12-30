"""Brings back the pictures of a published page, to refresh it after the local copies were deleted.

    python fetch_published.py <repository root> [--mod-id ID] [--force]

It takes mods/<mod-id>/curseforge/ of Team-Arcadia/images from a sparse, blobless clone (only that
folder is downloaded) and copies the pictures the page loads into images/ (icons/ kept as a
sub-folder) and the gallery stills into images/screenshots/. A file already on disk is kept unless
--force. The clone is made under images/preview/ (ignored by git) or where PAGE_TEMP points, and
removed afterwards. The mod id comes from images_base in images/tools/page.toml, else from mod_id
in a gradle.properties. Needs git.

Author: vyrriox
"""
import argparse
import os
import re
import shutil
import stat
import subprocess
import sys

IMAGES_URL = "https://github.com/Team-Arcadia/images.git"


def mod_id_of(root):
    spec = os.path.join(root, "images", "tools", "page.toml")
    if os.path.isfile(spec):
        found = re.search(r'^\s*images_base\s*=\s*"[^"]*/mods/([\w.-]+)/', open(spec, encoding="utf-8").read(), re.M)
        if found and found.group(1) != "MOD_ID":
            return found.group(1)
    for folder in [root] + [os.path.join(root, d) for d in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, d))]:
        props = os.path.join(folder, "gradle.properties")
        if os.path.isfile(props):
            found = re.search(r"^\s*mod_id\s*=\s*([\w.-]+)", open(props, encoding="utf-8", errors="replace").read(), re.M)
            if found:
                return found.group(1)
    return None


def git(args, cwd=None):
    out = subprocess.run(["git", "-c", "core.longpaths=true"] + args, cwd=cwd, capture_output=True, text=True)  # deep Windows paths
    if out.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {' '.join(out.stderr.split())[:300]}")


def remove(path):
    # Git marks its object files read-only, which shutil.rmtree cannot delete on Windows.
    shutil.rmtree(path, onerror=lambda f, p, _: (os.chmod(p, stat.S_IWRITE), f(p)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("repo")
    parser.add_argument("--mod-id")
    parser.add_argument("--force", action="store_true", help="overwrite files already on disk")
    args = parser.parse_args()
    root = os.path.abspath(args.repo)
    mod_id = args.mod_id or mod_id_of(root)
    if not mod_id:
        raise SystemExit("no mod id found (images_base in images/tools/page.toml, mod_id in gradle.properties): pass --mod-id")
    images = os.path.join(root, "images")
    work = os.path.join(os.environ.get("PAGE_TEMP") or os.path.join(images, "preview"), f"fetch-{mod_id}")
    if os.path.isdir(work):
        remove(work)
    os.makedirs(os.path.dirname(work), exist_ok=True)
    folder = f"mods/{mod_id}/curseforge"
    try:
        # init + fetch from inside the folder rather than clone: git then works with a relative
        # .git, and a deep folder does not hit the Windows path limit of its https helper.
        os.makedirs(work)
        git(["init", "--quiet"], cwd=work)
        git(["remote", "add", "origin", IMAGES_URL], cwd=work)
        git(["sparse-checkout", "set", folder], cwd=work)
        git(["fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", "main"], cwd=work)
        git(["checkout", "--quiet", "FETCH_HEAD"], cwd=work)
        source = os.path.join(work, *folder.split("/"))
        if not os.path.isdir(source):
            raise SystemExit(f"{folder} is not in Team-Arcadia/images: nothing was published for {mod_id}")
        copied = kept = 0
        for here, _, files in os.walk(source):
            rel = os.path.relpath(here, source)
            target_dir = os.path.normpath(os.path.join(images, rel))       # screenshots/ lands in images/screenshots/
            for name in files:
                target = os.path.join(target_dir, name)
                if os.path.exists(target) and not args.force:
                    kept += 1
                    continue
                os.makedirs(target_dir, exist_ok=True)
                shutil.copyfile(os.path.join(here, name), target)
                copied += 1
        print(f"{folder}: {copied} files copied into {images}, {kept} already there kept" + ("" if args.force else " (--force replaces them)"))
    finally:
        if os.path.isdir(work):
            remove(work)
    return 0


if __name__ == "__main__":
    sys.exit(main())
