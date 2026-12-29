# Generated from shared/craft.py by tools/sync_shared.py. Edit that file, then run the script.
"""Drives the ArtCraft suite: PhotoCraft (raster finishing), VectorCraft (vector art and type),
EffectCraft (motion design, After Effects style) and FilmCraft (editing).

    python craft.py check          # which apps are installed, their command line tools, the font count

Each app ships a headless CLI next to it (photocraft-cli, vectorcraft-cli, effectcraft-cli,
filmcraft-cli). Set ARTCRAFT_<APP> (ARTCRAFT_VECTORCRAFT...) to the full path of a CLI installed
elsewhere. Every function raises CraftError with the step that failed. `available(app)` says whether
an app is there, so a caller can fall back to its own Pillow drawing when one is missing. Set
CRAFT=off to work without the suite.

Author: vyrriox
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

# app -> (install folders, CLI name). The first folder is the display name.
APPS = {
    "photocraft": (("PhotoCraft", "Photocraft"), "photocraft-cli"),
    "vectorcraft": (("VectorCraft",), "vectorcraft-cli"),
    "effectcraft": (("EffectCraft",), "effectcraft-cli"),
    "filmcraft": (("FilmCraft",), "filmcraft-cli"),
}
_found = {}


class CraftError(RuntimeError):
    pass


def name(app):
    return APPS[app][0][0]


def find(app):
    """Full path of an app's command line tool, or None."""
    if app in _found:
        return _found[app]
    folders, exe = APPS[app]
    env = os.environ.get(f"ARTCRAFT_{app.upper()}")
    path = env if env and os.path.isfile(env) else shutil.which(exe)
    if not path:
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", ""),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"), "/Applications"]
        if sys.platform.startswith("linux"):                # Debian: /opt, user installs, AppImage folders
            roots += ["/opt", os.path.expanduser("~/.local/share"), os.path.expanduser("~/Applications")]
        candidates = (os.path.join(root, folder, file) for root in filter(None, roots)
                      for folder in folders for file in (exe + ".exe", exe))
        path = next((c for c in candidates if os.path.isfile(c)), None)
    _found[app] = path
    return path


def available(app):
    return os.environ.get("CRAFT", "on").lower() not in ("off", "0", "no") and find(app) is not None


def tool(app):
    path = find(app)
    if not path:
        raise CraftError(f"{name(app)} is not installed (ArtCraft launcher), or set ARTCRAFT_{app.upper()}")
    return path


def steps(out):
    """The JSON objects a CLI printed, one per line (lines that are not JSON are skipped)."""
    found = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return found


def _run(args, what, cwd=None):
    """Runs one CLI process and returns its stdout. Fails on a non-zero exit or on a step that
    reports an error, whether the CLI prints one JSON line per step or a single JSON document."""
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    out = proc.stdout
    failed = [s for s in steps(out) if isinstance(s, dict) and s.get("error")]
    if proc.returncode != 0 or failed:
        detail = (failed[0]["error"] if failed else None) or proc.stderr.strip() or out.strip()
        raise CraftError(f"{what} failed: {str(detail)[:800]}")
    return out


# ------------------------------------------------------------------ PhotoCraft

def pc_batch(actions, folder_in, folder_out):
    """Plays a list of [command, params] steps on every image of folder_in, into folder_out (PNG)."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
        json.dump(actions, handle)
        actions_file = handle.name
    try:
        _run([tool("photocraft"), "batch", "--actions", actions_file, "--in", folder_in, "--out", folder_out,
              "--format", "png"], "PhotoCraft batch")
    finally:
        os.remove(actions_file)


def pc_run(src=None, new=None, cmds=(), out=None, quality=None):
    """Opens src in PhotoCraft (or a new document from the `new` dict), runs [(command, params)...],
    saves `out` in any format PhotoCraft writes (.pcraft and .psd keep the layers, .png, .jpg, .webp)."""
    args = [tool("photocraft"), "run"]
    args += [os.path.abspath(src)] if src else ["--new", json.dumps(new or {})]
    for cmd, params in cmds:
        args += ["--cmd", cmd] + (["--params", json.dumps(params)] if params is not None else [])
    if out:
        args += ["--out", os.path.abspath(out)]
    if quality:
        args += ["--quality", str(quality)]
    return _run(args, f"PhotoCraft run -> {os.path.basename(out) if out else '(no output)'}")


def pc_convert(src, out, quality=None):
    args = [tool("photocraft"), "convert", os.path.abspath(src), os.path.abspath(out)]
    if quality:
        args += ["--quality", str(quality)]
    return _run(args, f"PhotoCraft convert {os.path.basename(src)} -> {os.path.basename(out)}")


# ------------------------------------------------------------------ VectorCraft

def vc_convert(src, out, scale=None, outline_text=False, artboard=None):
    """Opens src (svg, pdf, ai, png...) and exports out in the format its extension picks."""
    args = [tool("vectorcraft"), "convert", os.path.abspath(src), os.path.abspath(out)]
    if scale:
        args += ["--scale", str(scale)]
    if outline_text:
        args.append("--outline-text")
    if artboard is not None:
        args += ["--artboard", str(artboard)]
    return _run(args, f"VectorCraft convert {os.path.basename(src)} -> {os.path.basename(out)}")


def vc_run(src=None, cmds=(), exports=(), scale=None):
    """Opens src (or a new document), runs [(command id, params dict or None)...], exports each path."""
    args = [tool("vectorcraft"), "run"]
    if src:
        args += ["--in", os.path.abspath(src)]
    for cmd, params in cmds:
        args += ["--cmd", cmd] + (["--params", json.dumps(params)] if params is not None else [])
    for path in exports:
        args += ["--export", os.path.abspath(path)]
    if scale:
        args += ["--scale", str(scale)]
    return _run(args, f"VectorCraft run on {os.path.basename(src) if src else 'a new document'}")


def vc_outline_fit(src, out_svg):
    """Turns every text of src into paths and crops the artboard to the art: a tight, font-free SVG."""
    with open(src, encoding="utf-8", errors="replace") as handle:
        has_text = "<text" in handle.read()
    # type.createOutlines refuses a selection without text, so it only runs when there is some.
    cmds = [("select.all", None), ("type.createOutlines", None)] if has_text else []
    return vc_run(src, cmds + [("artboard.fitToArt", None)], exports=[out_svg])


def fonts():
    """The font families VectorCraft can set type in (bundled, added and installed on the system)."""
    for step in steps(vc_run(cmds=[("text.fontList", None)])):
        families = (step.get("result") or {}).get("families")
        if families:
            return families
    return []


# ------------------------------------------------------------------ SVG without the suite

def browser():
    """Chrome, Edge or Chromium, or None."""
    for exe in ("msedge", "microsoft-edge", "google-chrome", "chrome", "chromium", "chromium-browser"):
        if shutil.which(exe):
            return shutil.which(exe)
    paths = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
             "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    return next((path for path in paths if os.path.exists(path)), None)


def _svg_size(svg):
    head = re.search(r"<svg\b[^>]*>", svg, re.S)
    tag = head.group(0) if head else ""
    w = re.search(r'\bwidth="([\d.]+)(?:px)?"', tag)
    h = re.search(r'\bheight="([\d.]+)(?:px)?"', tag)
    if w and h:
        return float(w.group(1)), float(h.group(1))
    view = re.search(r'viewBox="[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)"', tag)
    if view:
        return float(view.group(1)), float(view.group(2))
    raise CraftError("SVG without a width, a height or a viewBox: its size is unknown")


def chromium_convert(src, out, scale=1.0, css=""):
    """Renders an SVG file to a transparent PNG with a headless browser, `scale` pixels per SVG unit."""
    from PIL import Image
    exe = browser()
    if not exe:
        raise CraftError("VectorCraft is not installed, nor Chrome, Edge or Chromium (apt install chromium)")
    with open(src, encoding="utf-8", errors="replace") as handle:
        svg = handle.read()
    w, h = _svg_size(svg)
    svg = re.sub(r"<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", "", svg, count=2)
    with tempfile.TemporaryDirectory(prefix="craft_svg_", ignore_cleanup_errors=True) as tmp:
        page, shot = os.path.join(tmp, "svg.html"), os.path.join(tmp, "shot.png")
        with open(page, "w", encoding="utf-8") as handle:
            handle.write('<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:transparent;overflow:hidden}'
                         f"body>svg{{display:block;width:{w}px;height:{h}px}}{css}</style>{svg}")
        # The device scale factor scales everything, with or without a viewBox; the window is cut after.
        cmd = [exe, "--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={os.path.join(tmp, 'profile')}", f"--force-device-scale-factor={scale}",
               "--default-background-color=00000000", f"--window-size={max(200, int(w) + 2)},{max(200, int(h) + 2)}",
               f"--screenshot={shot}", pathlib.Path(page).as_uri()]
        try:
            run = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=90, env=dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp))
        except subprocess.TimeoutExpired:
            raise CraftError(f"the browser took more than 90 s on {os.path.basename(src)}") from None
        if not os.path.exists(shot):
            tail = (run.stderr or "").strip().splitlines()[-1:] or ["no output"]
            raise CraftError(f"the browser did not render {os.path.basename(src)}: {tail[0]}")
        with Image.open(shot) as img:
            img.convert("RGBA").crop((0, 0, max(1, round(w * scale)), max(1, round(h * scale)))).save(out)
    return out


def svg_to_png(src, out, scale=1.0):
    """Renders an SVG file with VectorCraft, or with a headless browser where the suite is missing."""
    return vc_convert(src, out, scale=scale) if available("vectorcraft") else chromium_convert(src, out, scale)


# ------------------------------------------------------------------ EffectCraft

def js_path(path):
    """A path as a JavaScript string literal (forward slashes, quotes escaped)."""
    return json.dumps(os.path.abspath(path).replace("\\", "/"))


def ec_script(jsx, project_out=None, project_in=None):
    """Runs an ExtendScript-style script (the After Effects object model) and saves the project."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsx", delete=False, encoding="utf-8") as handle:
        handle.write(jsx)
        script = handle.name
    try:
        args = [tool("effectcraft")]
        args += ["--project", os.path.abspath(project_in)] if project_in else ["--empty"]
        args += ["script", script]
        if project_out:
            args += ["--save-as", os.path.abspath(project_out)]
        return _run(args, "EffectCraft script")
    finally:
        os.remove(script)


def ec_render_sequence(project, comp, folder, fps=None):
    """Renders a comp to RGBA PNG frames o_0000.png... in folder; returns their sorted paths."""
    os.makedirs(folder, exist_ok=True)
    args = [tool("effectcraft"), "--project", os.path.abspath(project), "render", "--comp", comp,
            "--out", os.path.join(os.path.abspath(folder), "o_[####].png"), "--format", "png", "--channels", "rgba"]
    if fps:
        args += ["--fps", str(fps)]
    _run(args, f"EffectCraft render of {comp}")
    return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.startswith("o_") and f.endswith(".png"))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2 or sys.argv[1] != "check":
        print(__doc__)
        return 0 if sys.argv[1:2] in (["-h"], ["--help"]) else 1
    for app in APPS:
        path = find(app)
        print(f"{name(app):12} {'found: ' + path if path else 'not installed'}")
    if find("vectorcraft"):
        try:
            print(f"{'Fonts':12} {len(fonts())}")
        except CraftError as error:
            print("ERROR:", error)
            return 2
    if os.environ.get("CRAFT", "on").lower() in ("off", "0", "no"):
        print("CRAFT=off: the suite will not be used")
    return 0


if __name__ == "__main__":
    sys.exit(main())
