"""Checks a CurseForge page before it is handed over.

    python check_page.py curseforge_page.md [--images images] [--online] [--private [owner/repo]] [--uploads [folder]]
                         [--siblings folder]

--images   the local images folder (default: the folder named images next to the page): every file
           the page loads from its own address must be there, and weigh less than 2 MB.
--online   asks each image address whether it answers (status, type, weight). Run it after the
           images are published. Every picture of the page's own address or of Team-Arcadia/images (its shared/ left out)
           that has a width= is also read online: the width must be its real width, or half of it
           for a picture drawn at twice its size (badges, icons, titles), and a badge must show about
           34 px high. A page built from local pictures that were never pushed, or rebuilt after they
           were deleted, shows them at the wrong size.
--private  the repository is private or its visibility unknown: any link into it is a dead link
           for a visitor. With owner/repo only that repository is looked for; alone, every link to
           a GitHub repository is reported.
--uploads  lists the files the page loads from its own address, the ones that must be online for
           the page to work. With a folder, also copies them there, laid out as they must be at
           that address: what to send to a site when the repository cannot serve them.
--siblings a folder of projects: compares the page with the other mod pages found there (four levels
           down) and lists what it repeats from them: section titles, the title shape, the accent, the
           order of its icons. A page is to be recognised as this mod's, so each line is a thing to change
           or to keep on purpose.

It also looks for template text left in place (an error) and for what makes a page look generated:
stock phrases, generic section titles, rows of five badges, feature lines without one concrete detail.

It prints the size of the page (bytes, visible words, images), then errors (the page must not
ship), then warnings (worth a look). Exit code 1 on errors. The first line also serves to compare
an old page with its replacement: run it on both.

Author: vyrriox
"""
import argparse
import glob
import html
import json
import os
import re
import shutil
import struct
import sys
import unicodedata
import urllib.request

ALLOWED_STYLES = {"text-align", "color", "background-color", "font-size", "font-family", "font-weight", "font-style", "text-decoration",
                  "display", "margin-left", "margin-right", "padding-left", "line-height", "width", "border"}
PAIRED = ["div", "p", "h1", "h2", "h3", "h4", "table", "tr", "td", "th", "span", "strong", "em", "a", "code", "ul", "ol", "li"]
WARN_BYTES = 40_000
MAX_BYTES = 52_000
MAX_IMAGE_BYTES = 2_000_000
SYMBOLS = [(0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0xFE0F, 0xFE0F), (0x2B00, 0x2BFF), (0x1F1E6, 0x1F1FF)]
EMOJI = re.compile("[" + "".join(chr(a) if a == b else f"{chr(a)}-{chr(b)}" for a, b in SYMBOLS) + "]")
EM_DASH = chr(0x2014)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
IMG_SRC = re.compile(r'<img\b[^>]*?\bsrc="([^"]+)"')
ANY_REPOSITORY = r"(?!Team-Arcadia/images\b)[\w.-]+/[\w.-]+"   # the shared images repository is public
SHARED_IMAGES = re.compile(r"team-arcadia\.github\.io/images/|Team-Arcadia/images[@/]", re.I)
HOUSE_PICTURES = re.compile(r"/images(?:@\w+)?/shared/")       # one picture for every page: its width is a choice of layout
TOOLKIT_FILES = re.compile(r"/(?:hero\.gif|divider\.\w+|(?:badge|lang|title)-[\w-]+\.\w+)$")   # names every page of the toolkit has
TEMPLATE = re.compile(r"/mods/MOD_ID/|discord\.gg/INVITE|github\.com/OWNER/|ko-fi\.com/NAME\b|https?://(?:www\.)?example\.(?:org|com)\b|"
                      r"<strong>Mod Name</strong>|TITLE TO WRITE|TITRE \S+ \S*CRIRE|What the banner shows, for someone|"
                      r"what the player gets, in sixteen words|the one line a visitor should remember")
# Phrases that fit any mod: each one can be deleted or replaced by a fact.
STOCK = re.compile("|".join((
    r"welcome to the (?:world|realm|universe) of", r"immers(?:e yourself|ive experience)", r"(?:dive|delve) into", r"embark on",
    r"to the next level", r"(?:elevate|enhance|transform|revolutioni[sz]e) your", r"unleash", r"seamless(?:ly)?", r"effortless(?:ly)?",
    r"whether you(?:'|\u2019|&#x27;|&#39;)?(?:re| are) an?", r"look no further", r"say goodbye to", r"game[- ]chang(?:er|ing)", r"cutting[- ]edge",
    r"a wide (?:range|variety) of", r"and (?:so )?much more", r"packed with", r"fully custom(?:izable|isable)", r"unforgettable",
    r"(?:is|are)(?:n't|n&#x27;t| not) just", r"not just an? [^.<]{2,40}, (?:it|but)",
    r"bienvenue dans (?:le monde|l(?:'|\u2019|&#x27;)univers)", r"plongez dans", r"que vous soyez", r"et bien plus(?: encore)?",
    r"exp\u00e9rience (?:unique|immersive|in\u00e9dite)", r"(?:transformez|r\u00e9volutionnez|sublimez) votre", r"n(?:'|\u2019|&#x27;)attendez plus",
    r"enti\u00e8rement (?:personnalisable|configurable)", r"inoubliable")), re.I)
GENERIC_TITLES = {"features", "key features", "main features", "features overview", "overview", "about", "about the mod", "introduction", "description",
                  "why choose this mod", "why this mod", "what it does", "how it works", "highlights", "fonctionnalites", "caracteristiques",
                  "presentation", "a propos", "ce qu'il fait", "ce qu'elle fait", "comment ca marche", "points forts"}
FEATURE = re.compile(r"<strong>([^<]{2,60})</strong></span>(.*?)</p>", re.S)
CONCRETE = re.compile(r"\d|<code>|\[[A-Z]|\b[A-Z][A-Z0-9]+\b|(?<=[a-z,;] )[A-Z][a-z]+|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve|"
                      r"une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)\b")
MAX_BADGE_ROW = 4
BADGE = re.compile(r"/badge-[\w-]+\.png$")
BADGE_HEIGHT = 34     # as shown: half of it cannot be read, twice of it is a picture drawn at 2x that lost its width
# What the moderation policies of CurseForge want after the description: donations, partners, the author's own site.
BOTTOM_ONLY = re.compile(r'href="[^"]*(?:stripe\.com|ko-fi\.com|patreon\.com|tipeee\.com|paypal\.(?:com|me)|buymeacoffee\.com|liberapay\.com|'
                         r'opencollective\.com|github\.com/sponsors)|/badge-(?:donate|partners|website)\.png')
HEAD_BYTES = 65_536   # enough for the size of a PNG, GIF, JPEG or WebP


def visible_words(page):
    """Words a visitor reads: tags, entities, image and link addresses are left out; a version number is one word."""
    text = re.sub(r"<[^>]+>", " ", page)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\]\([^)]*\)", " ", text)
    text = re.sub(r"&#?\w+;", " ", text)
    return len(re.findall(r"[^\W_]+(?:[.'’-][^\W_]+)*", text))


def local_file(url, images):
    """The file of the local images folder that an image address stands for: the longest tail of the
    address that names a file there (icons/heart.png before heart.png)."""
    parts = url.split("?")[0].split("#")[0].split("/")
    for start in range(len(parts)):
        tail = parts[start:]
        if not all(tail) or ":" in tail[0]:
            continue
        path = os.path.join(images, *tail)
        if os.path.isfile(path):
            return path
    return None


def images_base(page, images=None):
    """The address the page loads its own images from. It is worked out from the files of the local
    images folder, so it holds for any host: GitHub Pages (<owner>.github.io/<repo>/) or the legacy
    jsDelivr address for a public repository, a site of the user's for a private one. Without a local
    folder, a '/curseforge/' or '/images/' folder in the address gives it away."""
    urls = [u for u in IMG_SRC.findall(page) if "img.shields.io" not in u]
    if images and os.path.isdir(images):
        counts = {}
        for url in urls:
            path = local_file(url, images)
            if path:
                tail = os.path.relpath(path, images).replace(os.sep, "/")
                clean = url.split("?")[0].split("#")[0]
                base = clean[:len(clean) - len(tail)]
                counts[base] = counts.get(base, 0) + 1
        if counts:
            return max(counts, key=counts.get)
    for marker in ("/curseforge/", "/images/"):
        for url in urls:
            if marker in url:
                return url[:url.index(marker) + len(marker)]
    for url in urls:
        name = TOOLKIT_FILES.search(url)
        if name:
            return url[:name.start() + 1]
    return None


def plain(text):
    """Lower case, entities and accents gone: how two titles are compared."""
    text = html.unescape(text).replace("\u2019", "'").strip().lower()
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def section_titles(page):
    """The section titles, read from the alt text of their images (title-*) or from text headings."""
    found = []
    for attrs in re.findall(r"<img\b([^>]*)>", page):
        src, alt = re.search(r'\bsrc="([^"]+)"', attrs), re.search(r'\balt="([^"]*)"', attrs)
        if src and alt and re.search(r"/title-[^/]+$", src.group(1)):
            found.append(html.unescape(alt.group(1)).strip())
    found += [" ".join(re.sub(r"<[^>]+>", " ", h).split()) for h in re.findall(r"<h[23][^>]*>(.*?)</h[23]>", page, re.S) if "<img" not in h]
    found += [m.strip() for m in re.findall(r"^#{1,3} +(.+)$", page, re.M)]
    return [t for t in dict.fromkeys(found) if t]


def tells(page):
    """What makes a page look generated, or like any other mod's: a list of warnings."""
    out = []
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    stock = list(dict.fromkeys(m.group(0).lower() for m in STOCK.finditer(text)))
    if stock:
        out.append(f"{len(stock)} stock phrases ({', '.join(stock[:6])}): they fit any mod; say the fact instead, or cut")
    generic = [t for t in section_titles(page) if plain(t).rstrip("!?. ") in GENERIC_TITLES]
    if generic:
        out.append(f"section titles that fit any mod ({', '.join(generic[:4])}): name what happens in this one (\"Lock What You Choose\")")
    for line in page.splitlines():
        row = len(re.findall(r'<img [^>]*src="[^"]*(?:/badge-|img\.shields\.io)', line))
        if row > MAX_BADGE_ROW:
            out.append(f"a row of {row} badges: nobody reads the fifth; keep {MAX_BADGE_ROW} at most and move the rest to the footer")
    features = [(name, body) for name, body in FEATURE.findall(page) if len(body.split()) > 2]
    vague = [html.unescape(name).strip(" :\u00a0") for name, body in features if not CONCRETE.search(body)]
    if len(features) >= 6 and len(vague) > len(features) * 0.6:
        out.append(f"{len(vague)} of {len(features)} feature lines hold no number, key, command or name (such as '{vague[0]}'): "
                   "one concrete detail each is what makes them believable")
    return out


def look(path):
    """What a page shares or not with others: titles, icons in order, title shape and accent."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        page = handle.read()
    theme = {}
    file = os.path.join(os.path.dirname(os.path.abspath(path)), "images", "tools", "theme.json")
    if os.path.isfile(file):
        with open(file, encoding="utf-8") as handle:
            theme = json.load(handle)
    hero = re.search(r'src="([^"]+)/hero\.\w+"', page)
    mod = hero.group(1).split("/mods/")[-1] if hero else os.path.abspath(path)
    return {"mod": re.sub(r"[^a-z0-9]", "", mod.lower()), "titles": {plain(t): t for t in section_titles(page) if " / " not in t},   # bilingual ones are house blocks
           
            "icons": list(dict.fromkeys(re.findall(r"/icons/([\w-]+)\.\w+\"", page))), "shape": theme.get("shape"),
            "accent": str(theme.get("accent", "")).lower()}


def siblings(path, folder):
    """Prints what the page repeats from the other mod pages under a folder."""
    mine, others = look(path), {}
    for depth in ("", "*/", "*/*/", "*/*/*/", "*/*/*/*/"):
        for other in sorted(glob.glob(os.path.join(glob.escape(folder), depth + "*.md"))):
            if os.path.basename(other).lower() != "curseforge_page.md":
                continue
            seen = look(other)
            if seen["mod"] != mine["mod"]:                  # a worktree or a copy of the same mod is not another page
                others.setdefault(seen["mod"], seen)
    if not others:
        print(f"no other curseforge_page.md under {folder}")
        return
    total = len(others)
    print(f"compared with {total} other mod pages")
    for key, title in mine["titles"].items():
        count = sum(key in o["titles"] for o in others.values())
        if count:
            print(f"  title '{title}' is also on {count} of them")
    themed = [o for o in others.values() if o["shape"]]
    if mine["shape"] and themed:
        print(f"  shape '{mine['shape']}' is also the shape of {sum(o['shape'] == mine['shape'] for o in themed)} of {len(themed)}")
        same = sum(o["accent"] == mine["accent"] for o in themed)
        if same:
            print(f"  accent {mine['accent']} is also the accent of {same}")
    usual = [i for i in mine["icons"] if sum(i in o["icons"] for o in others.values()) * 3 >= total]
    if usual:
        print(f"  {len(usual)} of its {len(mine['icons'])} icons are on a third of the pages or more: {', '.join(usual[:8])}")


def online_error(url, error):
    """A readable reason for an image that does not load. jsDelivr refuses a GitHub repository over
    50 MB with a 403 whose body says so; the cure is the GitHub Pages address, never a purge."""
    code = getattr(error, "code", None)
    if code == 403 and "cdn.jsdelivr.net/gh/" in url:
        body = ""
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 page-check"})
            urllib.request.urlopen(req, timeout=20)
        except Exception as e:  # noqa: BLE001 - the body of the refusal is all we want
            try:
                body = e.read(400).decode("utf-8", "replace") if hasattr(e, "read") else ""
            except Exception:  # noqa: BLE001
                body = ""
        if "Package size exceeded" in body or not body:
            return (f"{url}: jsDelivr refuses the repository (HTTP 403{', Package size exceeded' if body else ''}): it is over "
                    "50 MB. Serve the page from GitHub Pages (https://<owner>.github.io/<repo>/..., references/hosting.md); "
                    "do not purge jsDelivr, a purged file is refused from then on")
    return f"{url}: {error}"


def picture_size(data):
    """(width, height) read from the first bytes of a PNG, GIF, JPEG or WebP, or None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    try:
        import io
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:  # noqa: BLE001 - not a picture, or not enough of it
        return None


def shown_widths(page, base):
    """(address, width) of every picture of the page's own address or of Team-Arcadia/images that
    carries a width=, and of every badge (None without one), once each."""
    pairs = []
    for attrs in re.findall(r"<img\b([^>]*)>", page):
        src = re.search(r'\bsrc="([^"]+)"', attrs)
        width = re.search(r'\bwidth="(\d+)"', attrs)
        if not src or not (width or BADGE.search(src.group(1))):
            continue
        url = src.group(1)
        if HOUSE_PICTURES.search(url) or not (SHARED_IMAGES.search(url) or (base and url.startswith(base))):
            continue
        pair = (url, int(width.group(1)) if width else None)
        if pair not in pairs:
            pairs.append(pair)
    return pairs


def width_errors(page, base, images, online_sizes):
    """The pictures shown at a width that is neither their real width nor half of it, and the badges that come out too
    small or too large."""
    errors = []
    for url, width in shown_widths(page, base):
        size = online_sizes.get(url)
        if not size:
            continue
        real = size[0]
        width = width or real
        if abs(width - real) <= 1 or abs(width - real / 2) <= 1:
            height = size[1] * width / real
            if BADGE.search(url) and not BADGE_HEIGHT * 0.7 < height < BADGE_HEIGHT * 1.4:
                errors.append(f"{url}: shown {height:.0f} px high, a badge is {BADGE_HEIGHT}: it needs width=\"{round(real * BADGE_HEIGHT / size[1])}\". "
                              "fetch_published.py, then build_page.py, sets it")
            continue
        message = (f"{url}: width=\"{width}\" but the picture online is {real} px wide: expected {round(real / 2)} "
                   f"(drawn at twice its size) or {real}")
        path = local_file(url, images) if images and os.path.isdir(images) else None
        if path:
            local = local_size(path)
            if local and local[0] != real:
                message += (f". The local copy is {local[0]} px wide: the page was built from pictures that are not published; "
                            "push them first, or bring the published ones back (fetch_published.py --force) and rebuild")
        errors.append(message)
    return errors


def local_size(path):
    with open(path, "rb") as handle:
        return picture_size(handle.read(HEAD_BYTES))


def online_size(url):
    """The size of a picture read from the first bytes the address serves."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 page-check", "Range": f"bytes=0-{HEAD_BYTES - 1}"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return picture_size(r.read(HEAD_BYTES))


def own_files(page, images):
    """Relative paths of the files the page loads from its own address, in the order of the page."""
    base = images_base(page, images)
    if not base:
        return base, []
    seen = []
    for url in IMG_SRC.findall(page):
        if url.startswith(base):
            rel = url[len(base):].split("?")[0].split("#")[0]
            if rel not in seen:
                seen.append(rel)
    return base, seen


def check(page, images=None, online=False, private=None):
    errors, warnings = [], []
    size = len(page.encode("utf-8"))
    if size > MAX_BYTES:
        warnings.append(f"the page weighs {size} bytes: more than any description found on CurseForge ({MAX_BYTES}); it may be refused")
    elif size > WARN_BYTES:
        warnings.append(f"the page weighs {size} bytes (over {WARN_BYTES}): shorten it if you can")

    for tag in PAIRED:
        opened = len(re.findall(rf"<{tag}(?=[\s>])", page))
        closed = page.count(f"</{tag}>")
        if opened != closed:
            errors.append(f"<{tag}>: {opened} opened, {closed} closed")

    for style in re.findall(r'style="([^"]*)"', page):
        for part in style.split(";"):
            name = part.split(":")[0].strip().lower()
            if name and name not in ALLOWED_STYLES:
                warnings.append(f"style '{name}' is dropped by CurseForge: {style!r}")
    aligned = len(re.findall(r'<(?:p|h\d|img) [^>]*align="', page))
    if aligned:
        warnings.append(f"{aligned} tags carry align=\"...\": CurseForge removes it; center with a wrapper that has style=\"text-align:center\"")
    if "text-align:center" not in page.replace("text-align: center", "text-align:center"):
        errors.append("nothing on the page uses text-align:center: on CurseForge everything will sit on the left")
    bare = [h for h in re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", page, re.S) if "<img" not in h and "font-size" not in h]
    bare += re.findall(r"^#{1,6} +(.+)$", page, re.M)
    if bare:
        sample = " ".join(re.sub(r"<[^>]+>", " ", bare[0]).split())[:40].encode("ascii", "replace").decode()
        warnings.append(f"{len(bare)} headings are plain text ('{sample}'...): CurseForge shows them small and grey; "
                        "use a title image, or a span with a font-size")

    coded = [c for c in re.findall(r"<code>(.*?)</code>", page, re.S) if re.search(r"&#?\w+;", c)]
    if coded:
        errors.append(f"{len(coded)} <code> with an entity ({coded[0][:40]}): CurseForge shows it as written (/ap&nbsp;list); "
                      "use plain spaces, and words instead of < and >")
    if re.search(r"<a [^>]*>\s+<img|<img[^>]*>\s+</a>", page):
        warnings.append("white space between <a> and <img>: CurseForge underlines it as link text; write <a ...><img ...></a> on one line")
    if re.search(r'href="\s*"', page):
        errors.append("a link has an empty address (href=\"\")")
    left = sorted(set(m.group(0) for m in TEMPLATE.finditer(page)))
    if left:
        errors.append(f"text of the template left on the page: {', '.join(left[:5])}")
    first = re.search(r"<h[2-6]\b|^#{2,6} ", page, re.M)
    if first and BOTTOM_ONLY.search(page, 0, first.start()):
        warnings.append("a donation, a partner or the author's own site stands above the first section: the moderation policies of CurseForge "
                        "want them at the bottom, after the description")
    warnings += tells(page)
    symbols = sorted(set(EMOJI.findall(page)))
    if symbols:
        named = ", ".join(f"U+{ord(s):04X} {unicodedata.name(s, 'unnamed').lower()}" for s in symbols[:8])
        warnings.append(f"{len(EMOJI.findall(page))} emoji or symbols ({named}{', ...' if len(symbols) > 8 else ''}): pages read better without, "
                        "and some do not render")
    if EM_DASH in page:
        warnings.append(f"{page.count(EM_DASH)} em dashes: use a colon, a comma or a full stop")
    for mail in sorted(set(EMAIL.findall(re.sub(r"https?://\S+", "", page)))):
        errors.append(f"e-mail address on a public page: {mail}")
    if re.search(r"img\.shields\.io/discord/\d+", page):
        warnings.append("a badge address holds the number of a Discord server: use a static badge that links to the invite")
    if "raw.githubusercontent.com" in page:
        warnings.append("images are loaded from raw.githubusercontent.com: GitHub limits anonymous requests there, a page with many images "
                        "ends up with broken ones. Use the GitHub Pages address https://<owner>.github.io/<repo>/... (references/hosting.md)")
    legacy = len(re.findall(r"cdn\.jsdelivr\.net/gh/Team-Arcadia/images@", page, flags=re.I))
    if legacy:
        warnings.append(f"{legacy} images come from jsDelivr: it refuses Team-Arcadia/images (over 50 MB) and only serves what it "
                        "still has in cache. Rebuild with images_base on https://team-arcadia.github.io/images/ once Pages is on")
    if private:
        slug = ANY_REPOSITORY if private == "*" else re.escape(private)
        hits = len(re.findall(rf"github(?:usercontent)?\.com/{slug}|cdn\.jsdelivr\.net/gh/{slug}", page, flags=re.I))
        for owner, repo in re.findall(r"https?://([\w-]+)\.github\.io/([\w.-]+)", page, flags=re.I):
            if re.fullmatch(slug, f"{owner}/{repo}", flags=re.I):
                hits += 1
        if hits and private == "*":
            errors.append(f"{hits} links or images point to a GitHub repository: a visitor cannot open them if that repository is private "
                          "(pass --private owner/repo to look for one repository only)")
        elif hits:
            errors.append(f"{hits} links or images point to the private repository {private}: visitors cannot open them")

    tags = re.findall(r"<img ([^>]*)>", page)
    for attrs in tags:
        if "alt=" not in attrs:
            warnings.append(f"image without alt text: {attrs[:80]}")
    urls = sorted(set(IMG_SRC.findall(page)))
    base, files = own_files(page, images)
    if images and not base:
        warnings.append(f"no image of the page matches a file of {images}: the page's own images could not be checked")
    present = [rel for rel in files if images and os.path.exists(os.path.join(images, rel.replace("/", os.sep)))]
    if images and files and not present and not online:
        warnings.append(f"none of the {len(files)} pictures of the page is in {images}: normal once they are published and the local ones "
                        "deleted; check them with --online, or bring them back with fetch_published.py")
    missing = [rel for rel in files if rel not in present] if present else []
    if len(missing) > 5:
        errors.append(f"{len(missing)} of the {len(files)} pictures the page loads are not in {images}: {', '.join(missing[:5])}...")
    for rel in present + (missing if len(missing) <= 5 else []):
        path = os.path.join(images, rel.replace("/", os.sep))
        if not os.path.exists(path):
            errors.append(f"the page loads {rel} but it is not in {images}")
        elif os.path.getsize(path) >= MAX_IMAGE_BYTES:
            errors.append(f"{rel} weighs {os.path.getsize(path) / 1e6:.2f} MB: 2 MB is the limit")
    if online:
        sized = {url for url, _ in shown_widths(page, base)}
        sizes = {}
        for url in urls:
            if "img.shields.io" in url:
                continue
            try:
                req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 page-check"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    kind = r.headers.get("Content-Type", "")
                    length = int(r.headers.get("Content-Length") or 0)
                    if not kind.startswith("image/"):
                        errors.append(f"{url}: served as '{kind}', not as an image")
                    if length >= MAX_IMAGE_BYTES:
                        errors.append(f"{url}: {length / 1e6:.2f} MB, 2 MB is the limit")
            except Exception as e:  # noqa: BLE001 - any failure means the image is not reachable
                errors.append(online_error(url, e))
                continue
            if url in sized:
                try:
                    sizes[url] = online_size(url)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{url}: its size could not be read ({e})")
                    continue
                if not sizes[url]:
                    errors.append(f"{url}: its size could not be read (not a PNG, GIF, JPEG or WebP)")
        errors += width_errors(page, base, images, sizes)
    return errors, warnings, {"bytes": size, "words": visible_words(page), "images": len(tags), "unique_images": len(urls), "images_base": base,
                              "files": files, "sized": len(sizes) if online else 0}


def uploads(files, base, images, folder):
    """Prints what must be online at the page's own address, and copies it into a folder when one is given."""
    total = 0
    print(f"files the page loads from {base}")
    if not images:
        print("  no local images folder (pass --images): their weights are unknown and nothing can be copied")
        for rel in files:
            print(f"  {rel}")
        return
    for rel in files:
        path = os.path.join(images, rel.replace("/", os.sep))
        weight = os.path.getsize(path) if os.path.exists(path) else 0
        total += weight
        shown = f"{weight / 1e3:8.0f} KB" if weight >= 1000 else f"{weight:5d} bytes"
        print(f"  {rel:<40} {shown}" + ("" if weight else "   MISSING"))
        if folder and weight:
            target = os.path.join(folder, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(path, target)
    print(f"  {len(files)} files, {total / 1e6:.1f} MB in all" + (f", copied to {folder}" if folder else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("page")
    parser.add_argument("--images")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--private", nargs="?", const="*", metavar="OWNER/REPO")
    parser.add_argument("--siblings", metavar="FOLDER")
    parser.add_argument("--uploads", nargs="?", const="", metavar="FOLDER")
    args = parser.parse_args()
    page = open(args.page, encoding="utf-8").read()
    images = args.images
    if not images:
        beside = os.path.join(os.path.dirname(os.path.abspath(args.page)), "images")
        images = beside if os.path.isdir(beside) else None
    errors, warnings, facts = check(page, images, args.online, args.private)
    print(f"{os.path.basename(args.page)}: {facts['bytes']} bytes, {facts['words']} visible words, {facts['images']} images "
          f"({facts['unique_images']} different), own images from {facts['images_base']}"
          + (f", {facts['sized']} widths checked online" if args.online else ""))
    for e in errors:
        print("ERROR  ", e)
    seen = set()
    for w in warnings:
        if w not in seen:
            seen.add(w)
            print("warning", w)
    if not errors and not warnings:
        print("nothing to report")
    if args.siblings:
        siblings(args.page, args.siblings)
    if args.uploads is not None and facts["images_base"]:
        uploads(facts["files"], facts["images_base"], images, args.uploads)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
