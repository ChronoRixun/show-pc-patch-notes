#!/usr/bin/env python3
"""Build the static patch notes site for The Show PC.

Standard library only. Steps: fetch releases from the GitHub API (or read
the cache with --offline), save them to ./cache/, then render ./site/.

    py -3.11 tools/build.py              # fetch, cache, render
    py -3.11 tools/build.py --offline    # render from ./cache/ only
    py -3.11 tools/build.py --out DIR    # write the site somewhere else
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"
USER_AGENT = "show-pc-patch-notes-builder"
BUILD_MARKER = ".patch-notes-build"
STATIC_DIR = Path(__file__).resolve().parent / "static"


class BuildError(Exception):
    pass


class MissingTranslation(BuildError):
    pass


# ---------------------------------------------------------------------------
# Sanitizer
# ---------------------------------------------------------------------------

ALLOWED_TAGS = {
    "p", "ul", "ol", "li", "strong", "em", "code", "pre", "a",
    "h1", "h2", "h3", "h4", "table", "thead", "tbody", "tr", "th", "td",
    "br", "hr", "blockquote",
}
RENAME_TAGS = {"b": "strong", "i": "em", "tt": "code", "kbd": "code", "samp": "code"}
# Dropped together with everything inside them.
DROP_WITH_CONTENT = {
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet",
    "svg", "math", "template", "noscript", "textarea", "select", "option",
    "button", "form", "video", "audio", "canvas", "map", "head", "title",
    "noembed", "noframes", "xmp", "plaintext",
}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr", "keygen",
}
HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
_SAFE_URL = re.compile(r"^https?://[^\s\x00-\x1f\x7f\"'<>`]+$", re.IGNORECASE)


@dataclass
class Node:
    tag: str | None  # None for the document root
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)  # Node or str


def safe_href(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    return value if _SAFE_URL.match(value) else None


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node(None)
        self.stack = [self.root]
        self.skip_tag: str | None = None
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.skip_tag is not None:
            if tag == self.skip_tag:
                self.skip_depth += 1
            return
        tag = RENAME_TAGS.get(tag, tag)
        if tag in DROP_WITH_CONTENT:
            if tag not in VOID_TAGS:
                self.skip_tag, self.skip_depth = tag, 1
            return
        if tag in VOID_TAGS:
            if tag in ALLOWED_TAGS:
                self.stack[-1].children.append(Node(tag))
            return
        kept = {}
        if tag == "a":
            href = safe_href(dict(attrs).get("href"))
            if href:
                kept["href"] = href
        node = Node(tag, kept)
        self.stack[-1].children.append(node)
        self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_tag is not None:
            if tag == self.skip_tag:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skip_tag = None
            return
        tag = RENAME_TAGS.get(tag, tag)
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.skip_tag is None and data:
            self.stack[-1].children.append(data)


def parse_html(fragment: str) -> Node:
    """Parse an HTML fragment into a tree that holds only safe content."""
    builder = _TreeBuilder()
    builder.feed(fragment or "")
    builder.close()
    return builder.root


def text_content(node) -> str:
    if isinstance(node, str):
        return node
    return "".join(text_content(c) for c in node.children)


def render_nodes(nodes, heading_shift=None) -> str:
    """Serialize sanitized nodes. heading_shift maps a source heading level
    (1-4) to an output level (1-6); None keeps the level."""
    out = []
    for n in nodes:
        if isinstance(n, str):
            out.append(html.escape(n, quote=False))
            continue
        tag = n.tag
        if tag in ("br", "hr"):
            out.append(f"<{tag}>")
            continue
        inner = render_nodes(n.children, heading_shift)
        if tag not in ALLOWED_TAGS or (tag == "a" and "href" not in n.attrs):
            out.append(inner)  # unwrap: keep the text, lose the tag
            continue
        if tag in HEADING_TAGS and heading_shift is not None:
            tag = f"h{heading_shift(HEADING_TAGS[tag])}"
        attrs = ""
        if tag == "a":
            attrs = f' href="{html.escape(n.attrs["href"], quote=True)}"'
        out.append(f"<{tag}{attrs}>{inner}</{tag}>")
    return "".join(out)


def sanitize(fragment: str) -> str:
    return render_nodes(parse_html(fragment).children)


# ---------------------------------------------------------------------------
# Sections, previews and known issues
# ---------------------------------------------------------------------------

KNOWN_RE = re.compile(
    r"^(?:known|problemas conocidos|limitaciones conocidas|"
    r"problèmes connus|limites connues|Известные проблемы|Известные ограничения|"
    r"알려진 문제|알려진 제한 사항|problemas conhecidos|limitações conhecidas)\b", re.IGNORECASE
)
PREVIEW_RE = re.compile(
    r"\b(new|fix|fixed|fixes|what|whats|changes|changed|novedades|correcciones|cambios|qué|"
    r"nouveautés|corrections|что нового|исправления|새로운 기능|수정 사항|novidades|correções)\b",
    re.IGNORECASE,
)


@dataclass
class Section:
    title: str | None
    nodes: list


@dataclass
class Notes:
    sections: list  # first one is the intro (title None)
    split_level: int

    def find(self, pattern) -> Section | None:
        for s in self.sections:
            if s.title and pattern.search(s.title):
                return s
        return None


def _is_blank(n) -> bool:
    return isinstance(n, str) and not n.strip()


def pseudo_heading(node) -> str | None:
    """<p><strong>Known issues</strong></p> acts as a heading in some notes."""
    if not isinstance(node, Node) or node.tag != "p":
        return None
    kids = [c for c in node.children if not _is_blank(c)]
    if len(kids) != 1 or not isinstance(kids[0], Node) or kids[0].tag != "strong":
        return None
    text = " ".join(text_content(kids[0]).split()).rstrip(":").strip()
    if not text or len(text) > 60 or text.endswith(".") or ". " in text:
        return None
    return text


def parse_notes(body_html: str) -> Notes:
    root = parse_html(body_html)
    top = [n for n in root.children if not _is_blank(n)]
    real = [HEADING_TAGS[n.tag] for n in top if isinstance(n, Node) and n.tag in HEADING_TAGS]
    split_level = min(real) if real else 0  # 0: split on pseudo-headings

    def heading_of(n):
        if split_level:
            if isinstance(n, Node) and HEADING_TAGS.get(n.tag) == split_level:
                return " ".join(text_content(n).split()).rstrip(":").strip()
            return None
        return pseudo_heading(n)

    sections = [Section(None, [])]
    for n in top:
        title = heading_of(n)
        if title is not None:
            sections.append(Section(title, []))
        else:
            sections[-1].nodes.append(n)
    return Notes(sections, split_level)


def split_preview(notes: Notes):
    """Return (preview_sections, rest_sections). The preview is the intro and
    the first change-notes section ("What's new", "New in", "Fixed in"...)."""
    intro, titled = notes.sections[0], notes.sections[1:]
    if not titled:
        blocks = intro.nodes
        return [Section(None, blocks[:3])], ([Section(None, blocks[3:])] if blocks[3:] else [])
    pick = next((s for s in titled if PREVIEW_RE.search(s.title.replace("'", ""))), titled[0])
    preview = ([intro] if intro.nodes else []) + [pick]
    rest = [s for s in titled if s is not pick]
    return preview, rest


def known_issues(notes: Notes) -> Section | None:
    return notes.find(KNOWN_RE)


def render_sections(sections, notes: Notes, base: int) -> str:
    """Section titles become <h{base}>; deeper headings follow below it."""
    split = notes.split_level or 2

    def shift(level):
        return max(base + 1, min(6, base + (level - split)))

    out = []
    for s in sections:
        if s.title:
            out.append(f"<h{base}>{html.escape(s.title, quote=False)}</h{base}>")
        out.append(render_nodes(s.nodes, shift))
    return "".join(out)


# ---------------------------------------------------------------------------
# Versions and releases
# ---------------------------------------------------------------------------

def version_from_tag(tag: str) -> str:
    return re.sub(r"^(set-)?v", "", tag)


def version_key(version: str):
    core, _, pre = version.partition("-")
    nums = tuple(int(p) if p.isdigit() else 0 for p in core.split("."))
    pre_parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return (nums, 0 if pre else 1, pre_parts)


def channel_of(raw: dict) -> str:
    return "beta" if raw.get("prerelease") else "stable"


@dataclass
class Release:
    source: str
    tag: str
    version: str
    name: str
    channel: str
    published: str
    url: str
    notes: Notes
    assets: list
    translations: dict[str, Notes] = field(default_factory=dict)

    def localized_notes(self, lang: str) -> tuple[Notes, str]:
        if lang in self.translations:
            return self.translations[lang], lang
        return self.notes, "en"

    @property
    def date(self) -> str:
        return self.published[:10]

    def anchor(self) -> str:
        return f"{self.source}-{self.version}"


def sort_releases(releases, source_order=None):
    """Newest first: published time, then source order, then version."""
    order = source_order or {}
    return sorted(
        releases,
        key=lambda r: (r.published, -order.get(r.source, 0), version_key(r.version), r.tag),
        reverse=True,
    )


def current_versions(releases):
    """(latest stable, latest beta if its version is newer than the stable)."""
    stables = sort_releases([r for r in releases if r.channel == "stable"])
    betas = sort_releases([r for r in releases if r.channel == "beta"])
    stable = stables[0] if stables else None
    beta = betas[0] if betas else None
    if beta and stable and version_key(beta.version) <= version_key(stable.version):
        beta = None
    return stable, beta


def select_releases(source: dict, raw_list: list, owner: str, report: list) -> list:
    pattern = re.compile(source["tag_pattern"])
    kept = []
    for raw in raw_list:
        tag = raw.get("tag_name", "")
        author = (raw.get("author") or {}).get("login", "")
        why = None
        if raw.get("draft"):
            why = "draft"
        elif author != owner:
            why = f"author {author or 'unknown'} is not {owner}"
        elif not pattern.search(tag):
            why = f"tag does not match {source['tag_pattern']}"
        elif not raw.get("published_at"):
            why = "not published"
        if why:
            report.append(f"skip {source['repo']} {tag}: {why}")
            continue
        kept.append(Release(
            source=source["id"],
            tag=tag,
            version=version_from_tag(tag),
            name=(raw.get("name") or "").strip(),
            channel=channel_of(raw),
            published=raw["published_at"],
            url=raw.get("html_url", ""),
            notes=parse_notes(raw.get("body_html") or ""),
            assets=[{"name": a.get("name", ""), "url": a.get("browser_download_url", "")}
                    for a in raw.get("assets") or []],
        ))
    return sort_releases(kept)


# ---------------------------------------------------------------------------
# Fetching and cache
# ---------------------------------------------------------------------------

KEEP_FIELDS = ("tag_name", "name", "draft", "prerelease", "published_at", "created_at", "html_url", "body_html")


def trim_release(raw: dict) -> dict:
    out = {k: raw.get(k) for k in KEEP_FIELDS}
    out["author"] = {"login": (raw.get("author") or {}).get("login")}
    out["assets"] = [{"name": a.get("name"), "size": a.get("size"),
                      "browser_download_url": a.get("browser_download_url")}
                     for a in raw.get("assets") or []]
    return out


def github_token() -> str | None:
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(var):
            return os.environ[var]
    try:
        res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
        token = res.stdout.strip()
        return token or None
    except (OSError, subprocess.SubprocessError):
        return None


def fetch_releases(repo: str, token: str | None) -> list:
    url = f"{API}/repos/{repo}/releases?per_page=100"
    out = []
    while url:
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github.html+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        })
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                out.extend(json.load(resp))
                link = resp.headers.get("Link", "")
        except urllib.error.HTTPError as e:
            raise BuildError(f"GitHub API {e.code} for {repo}: {e.reason}") from e
        except urllib.error.URLError as e:
            raise BuildError(f"cannot reach GitHub for {repo}: {e.reason}") from e
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = m.group(1) if m else None
    return out


def cache_file(cache_dir: Path, repo: str) -> Path:
    return cache_dir / (repo.replace("/", "__") + ".json")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                    encoding="utf-8", newline="\n")


def enabled_sources(config: dict) -> list:
    return [source for source in config["sources"] if source.get("enabled", True)]


def fetch_all(config: dict, cache_dir: Path) -> None:
    token = github_token()
    for source in enabled_sources(config):
        raw = fetch_releases(source["repo"], token)
        write_json(cache_file(cache_dir, source["repo"]), [trim_release(r) for r in raw])
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
    write_json(cache_dir / "meta.json", {"fetched_at": now.isoformat().replace("+00:00", "Z")})


def load_cache(config: dict, cache_dir: Path, report: list) -> tuple[dict, str | None]:
    data = {}
    for source in enabled_sources(config):
        path = cache_file(cache_dir, source["repo"])
        if path.exists():
            data[source["id"]] = json.loads(path.read_text(encoding="utf-8"))
        else:
            report.append(f"warn {source['repo']}: no cache file {path.name}, treated as no releases")
            data[source["id"]] = []
    meta_path = cache_dir / "meta.json"
    fetched = None
    if meta_path.exists():
        fetched = json.loads(meta_path.read_text(encoding="utf-8")).get("fetched_at")
    return data, fetched


# ---------------------------------------------------------------------------
# Translations
# ---------------------------------------------------------------------------

def translated_notes(directory: Path, lang: str, repo: str, tag: str) -> Notes | None:
    # A tag can contain path separators. Only look up single-file release tags.
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", tag):
        return None
    path = directory / lang / repo.replace("/", "__") / (tag + ".html")
    try:
        fragment = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    notes = parse_notes(fragment)
    return notes if any(section.title or section.nodes for section in notes.sections) else None


class Translator:
    def __init__(self, lang: str, strings: dict):
        self.lang = lang
        self.strings = strings

    def raw(self, key: str) -> str:
        if key not in self.strings:
            raise MissingTranslation(f"i18n/{self.lang}.json is missing the key {key!r}")
        return self.strings[key]

    def __call__(self, key: str, **html_values) -> str:
        """Escaped string; placeholder values must already be safe HTML."""
        try:
            return html.escape(self.raw(key), quote=True).format(**html_values)
        except (KeyError, IndexError) as e:
            raise MissingTranslation(f"i18n/{self.lang}.json {key!r}: bad placeholder {e}") from e

    def date(self, iso_date: str) -> str:
        y, m, d = (int(p) for p in iso_date[:10].split("-"))
        fmt = self.raw("date_format_day1" if d == 1 else "date_format")
        return html.escape(fmt.format(year=y, month=self.raw(f"month_{m}"), day=d), quote=True)

    def short_date(self, iso_date: str, ref_year: int) -> str:
        """"Dec 6" / "6 dic"; the year is added when it differs from ref_year."""
        y, m, d = (int(p) for p in iso_date[:10].split("-"))
        fmt = self.raw("date_format_short" if y == ref_year else "date_format_short_year")
        return html.escape(fmt.format(year=y, month=self.raw(f"month_abbr_{m}"), day=d), quote=True)


def load_i18n(i18n_dir: Path, languages: list) -> dict:
    tables = {}
    for lang in languages:
        path = i18n_dir / f"{lang}.json"
        if not path.exists():
            raise MissingTranslation(f"missing translation file {path}")
        tables[lang] = json.loads(path.read_text(encoding="utf-8"))
    base = set(tables[languages[0]])
    for lang, table in tables.items():
        missing = sorted(base - set(table))
        extra = sorted(set(table) - base)
        if missing or extra:
            raise MissingTranslation(f"i18n/{lang}.json keys differ from {languages[0]}: "
                                     f"missing {missing}, extra {extra}")
        empty = sorted(k for k, v in table.items() if not isinstance(v, str) or not v.strip())
        if empty:
            raise MissingTranslation(f"i18n/{lang}.json has empty values: {empty}")
    return {lang: Translator(lang, table) for lang, table in tables.items()}


# ---------------------------------------------------------------------------
# Design assets
# ---------------------------------------------------------------------------

def png_size(path: Path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


@dataclass
class Design:
    hero_art: str | None = None      # assets/banner-art.png behind the index hero
    mark: str | None = None          # small logo next to the site name
    icons: list = field(default_factory=list)  # (rel, file, type, sizes)
    og_image: str | None = None
    og_size: tuple | None = None
    tokens: bool = False
    copies: list = field(default_factory=list)  # (src Path, dest relative path)


def scan_design(design_dir: Path) -> Design:
    """Pick up the files the design set provides. Anything missing falls back
    to CSS. header-banner*.png is for READMEs and Discord, not the site."""
    d = Design()
    if not design_dir or not design_dir.is_dir():
        return d
    files = sorted(p for p in design_dir.iterdir() if p.is_file())
    names = {p.name: p for p in files}

    if "banner-art.png" in names:
        d.hero_art = "assets/banner-art.png"
        d.copies.append((names["banner-art.png"], d.hero_art))
    for p in files:
        n = p.name.lower()
        if n.startswith("favicon"):
            if n.endswith(".svg"):
                d.icons.append(("icon", p.name, "image/svg+xml", None))
            elif n.endswith(".ico"):
                d.icons.append(("icon", p.name, "image/x-icon", "any"))
            elif n.endswith(".png"):
                size = png_size(p)
                d.icons.append(("icon", p.name, "image/png", f"{size[0]}x{size[1]}" if size else None))
            else:
                continue
            d.copies.append((p, f"assets/{p.name}"))
        elif n.startswith("apple-touch-icon") and n.endswith(".png"):
            d.icons.append(("apple-touch-icon", p.name, None, None))
            d.copies.append((p, f"assets/{p.name}"))
    if "favicon.svg" in names:
        d.mark = "assets/favicon.svg"
    elif "favicon-32.png" in names:
        d.mark = "assets/favicon-32.png"
    if "og-image.png" in names:
        d.og_image = "og-image.png"
        d.og_size = png_size(names["og-image.png"])
        d.copies.append((names["og-image.png"], "og-image.png"))
    if "tokens.css" in names:
        d.tokens = True
        d.copies.append((names["tokens.css"], "tokens.css"))
    return d


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

CURRENT_PAGE = ' aria-current="page"'
CURRENT_TRUE = ' aria-current="true"'
THEME_COLOR = "#0A1222"

_ICON_PATHS = {
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "download": '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "warn": '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2v.3"/>',
}


def icon(name: str, cls: str = "icon") -> str:
    return f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">{_ICON_PATHS[name]}</svg>'


def esc(s) -> str:
    return html.escape(str(s), quote=True)


@dataclass
class Ctx:
    config: dict
    sources: list            # page sources (not archives), in config order
    archives: dict           # main source id -> list of archive source configs
    releases: dict           # source id -> sorted releases
    design: Design
    updated: str             # YYYY-MM-DD
    langs: list
    tr: dict                 # lang -> Translator
    source_by_id: dict = field(default_factory=dict)
    order: dict = field(default_factory=dict)


def lang_dir(ctx: Ctx, lang: str) -> str:
    return "" if lang == ctx.langs[0] else f"{lang}/"


def up(ctx: Ctx, lang: str) -> str:
    return "" if lang == ctx.langs[0] else "../"


def page_href(ctx: Ctx, from_lang: str, to_lang: str, page: str) -> str:
    if from_lang == to_lang:
        return page
    return f"{up(ctx, from_lang)}{lang_dir(ctx, to_lang)}{page}"


def abs_url(ctx: Ctx, lang: str, page: str) -> str | None:
    base = (ctx.config.get("SITE_URL") or "").strip()
    if not base:
        return None
    if not base.endswith("/"):
        base += "/"
    return base + lang_dir(ctx, lang) + ("" if page == "index.html" else page)


def short_label(ctx: Ctx, t: Translator, src: dict) -> str:
    """Nav and chip label: "Launcher" (translated) or "Show 23"."""
    return t(src["label_key"]) if src.get("label_key") else esc(src["label"])


def full_label(ctx: Ctx, t: Translator, src: dict) -> str:
    """Page title label: "Launcher" (translated) or "MLB The Show 23"."""
    return t(src["label_key"]) if src.get("label_key") else esc(src.get("full_name") or src["label"])


def source_page(ctx: Ctx, src: dict) -> str:
    return src.get("page") or ctx.source_by_id[src["archive_for"]]["page"]


def head_html(ctx: Ctx, lang: str, page: str, title: str, description: str) -> str:
    t = ctx.tr[lang]
    p = up(ctx, lang)
    site = esc(ctx.config["SITE_TITLE"])
    lines = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title} · {site}</title>",
        f'<meta name="description" content="{description}">',
        f'<meta name="theme-color" content="{THEME_COLOR}">',
        '<meta name="color-scheme" content="dark light">',
        # Apply a saved theme before first paint; no saved choice follows the system.
        "<script>try{var s=localStorage.getItem(\"showpc-theme\");"
        "if(s===\"light\"||s===\"dark\")document.documentElement.setAttribute(\"data-theme\",s)}catch(e){}</script>",
    ]
    canonical = abs_url(ctx, lang, page)
    if canonical:
        lines.append(f'<link rel="canonical" href="{esc(canonical)}">')
    for other in ctx.langs:
        href = abs_url(ctx, other, page) or page_href(ctx, lang, other, page)
        lines.append(f'<link rel="alternate" hreflang="{esc(ctx.tr[other].raw("html_lang"))}" href="{esc(href)}">')
    default_href = abs_url(ctx, ctx.langs[0], page) or page_href(ctx, lang, ctx.langs[0], page)
    lines.append(f'<link rel="alternate" hreflang="x-default" href="{esc(default_href)}">')
    lines += [
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{site}">',
        f'<meta property="og:title" content="{title} · {site}">',
        f'<meta property="og:description" content="{description}">',
        f'<meta property="og:locale" content="{esc(t.raw("og_locale"))}">',
    ]
    for other in ctx.langs:
        if other != lang:
            lines.append(f'<meta property="og:locale:alternate" content="{esc(ctx.tr[other].raw("og_locale"))}">')
    if canonical:
        lines.append(f'<meta property="og:url" content="{esc(canonical)}">')
    if ctx.design.og_image:
        base = (ctx.config.get("SITE_URL") or "").strip()
        img = esc((base.rstrip("/") + "/" if base else p) + ctx.design.og_image)
        lines.append(f'<meta property="og:image" content="{img}">')
        if ctx.design.og_size:
            lines.append(f'<meta property="og:image:width" content="{ctx.design.og_size[0]}">')
            lines.append(f'<meta property="og:image:height" content="{ctx.design.og_size[1]}">')
        lines.append(f'<meta property="og:image:alt" content="{site}">')
        lines.append('<meta name="twitter:card" content="summary_large_image">')
        lines.append(f'<meta name="twitter:image" content="{img}">')
    for rel, name, typ, sizes in ctx.design.icons:
        attrs = f' type="{typ}"' if typ else ""
        attrs += f' sizes="{sizes}"' if sizes else ""
        lines.append(f'<link rel="{rel}" href="{p}assets/{esc(name)}"{attrs}>')
    lines.append(f'<link rel="stylesheet" href="{p}style.css">')
    lines.append(f'<script src="{p}site.js" defer></script>')
    return "\n".join(lines)


def nav_items(ctx: Ctx, lang: str):
    t = ctx.tr[lang]
    items = [("index.html", t("nav_whats_new")), ("start.html", t("nav_start_here")),
             ("online.html", t("nav_online"))]
    return items + [(s["page"], short_label(ctx, t, s)) for s in ctx.sources]


def header_html(ctx: Ctx, lang: str, page: str) -> str:
    t = ctx.tr[lang]
    p = up(ctx, lang)
    site = esc(ctx.config["SITE_TITLE"])
    mark = (f'<img src="{p}{ctx.design.mark}" alt="" width="32" height="32">' if ctx.design.mark
            else '<i class="brand-mark" aria-hidden="true"></i>')
    brand = (f'<a class="brand" href="{page_href(ctx, lang, lang, "index.html")}">{mark}'
             f'<b>{site}</b><span>{t("site_tagline")}</span></a>')
    links = "".join(f'<a href="{page_href(ctx, lang, lang, href)}"{CURRENT_PAGE if href == page else ""}>{label}</a>'
                    for href, label in nav_items(ctx, lang))
    nav = f'<nav class="nav" aria-label="{t("nav_label_main")}">{links}</nav>'

    me = ctx.tr[lang]
    lang_items = "".join(
        f'<li><a href="{page_href(ctx, lang, other, page)}" hreflang="{esc(ctx.tr[other].raw("html_lang"))}" '
        f'lang="{esc(ctx.tr[other].raw("html_lang"))}" data-lang="{esc(other)}"'
        f'{CURRENT_TRUE if other == lang else ""}>{ctx.tr[other]("lang_name")}'
        f'<small>{esc(other.upper())}</small></a></li>'
        for other in ctx.langs)
    lang_menu = (f'<details class="lang"><summary class="lang-btn" aria-label="{me("language_button", name=me("lang_name"))}">'
                 f'{icon("globe")}<span class="name">{me("lang_name")}</span><span class="code">{esc(lang.upper())}</span>'
                 f'{icon("chevron")}</summary>\n'
                 f'<nav aria-label="{t("language_label")}"><ul class="lang-menu">{lang_items}</ul></nav></details>')
    theme = (f'<button class="icon-btn theme-btn" type="button" data-theme-toggle hidden '
             f'data-label-light="{t("theme_to_light")}" data-label-dark="{t("theme_to_dark")}" '
             f'aria-label="{t("theme_to_light")}">{icon("moon", "icon moon")}{icon("sun", "icon sun")}</button>')
    menu_links = "".join(f'<li><a href="{page_href(ctx, lang, lang, href)}"{CURRENT_PAGE if href == page else ""}>{label}</a></li>'
                         for href, label in nav_items(ctx, lang))
    menu = (f'<details class="menu"><summary class="icon-btn menu-btn" aria-label="{t("menu")}">{icon("menu")}</summary>\n'
            f'<nav aria-label="{t("nav_label_main")}"><ul class="menu-sheet">{menu_links}</ul></nav></details>')
    return (f'<a class="skip-link" href="#main">{t("skip_to_content")}</a>\n'
            f'<header class="site-header"><div class="wrap">\n{brand}\n{nav}\n'
            f'<div class="header-tools">\n{lang_menu}\n{theme}\n{menu}\n</div>\n</div></header>')


def footer_html(ctx: Ctx, lang: str) -> str:
    t = ctx.tr[lang]
    discord = esc(ctx.config.get("DISCORD_INVITE_URL") or "https://discord.gg/")
    updated = f'<time datetime="{esc(ctx.updated)}">{t.date(ctx.updated)}</time>'
    return (f'<footer class="site-footer"><div class="wrap">\n<p class="disclaimer">{t("footer_disclaimer")}</p>\n'
            f'<p class="footer-links"><a href="{discord}">{t("footer_discord")}</a>'
            f'<span aria-hidden="true"> · </span>{t("footer_updated", date=updated)}</p>\n</div></footer>')


def page_html(ctx: Ctx, lang: str, page: str, title: str, description: str, body: str, page_id: str) -> str:
    """body holds everything between the header and the footer; it must
    contain the element with id="main"."""
    t = ctx.tr[lang]
    is_root = lang == ctx.langs[0] and page == "index.html"
    attrs = (f' lang="{esc(t.raw("html_lang"))}" dir="ltr" data-page="{esc(page_id)}"'
             f' data-langs="{esc(" ".join(ctx.langs))}"' + (' data-root="1"' if is_root else ""))
    return (f"<!DOCTYPE html>\n<html{attrs}>\n<head>\n{head_html(ctx, lang, page, title, description)}\n"
            f"</head>\n<body>\n{header_html(ctx, lang, page)}\n{body}\n{footer_html(ctx, lang)}\n</body>\n</html>\n")


def badge(t: Translator, channel: str, small: bool = False) -> str:
    size = " small" if small else ""
    return f'<span class="badge {channel}{size}">{t("channel_" + channel)}</span>'


def issues_callout(t: Translator, title: str, body: str, body_lang: str, extra: str = "") -> str:
    return (f'<aside class="issues" aria-label="{title}"><p class="issues-head">{icon("warn")}{title}</p>\n'
            f'{extra}<div class="issues-body" lang="{body_lang}">{body}</div></aside>')


def card_html(ctx: Ctx, lang: str, r: Release, level: int, on_index: bool) -> str:
    """One release card. level is the heading level of the card title."""
    t = ctx.tr[lang]
    src = ctx.source_by_id[r.source]
    date = f'<time datetime="{esc(r.date)}">{t.date(r.date)}</time>'
    if on_index:
        top = (f'<span class="code-tile" aria-hidden="true">{esc(src.get("tile", ""))}</span>'
               f'<a class="game" href="{page_href(ctx, lang, lang, source_page(ctx, src))}">{full_label(ctx, t, src)}</a>')
    else:
        top = f'<span class="card-date">{date}</span>'
    plain = {f"{n} {r.version}".lower() for n in (src.get("full_name"), src.get("label"), "show-pc launcher", "show-pc") if n}
    name = f'<span lang="en">{esc(r.name)}</span>' if r.name and r.name.lower() not in plain else ""
    meta_date = ""
    if on_index:  # the date column hides on phones, so the date moves into the meta line there
        sep = '<span aria-hidden="true"> · </span>' if name else ""
        meta_date = f'<span class="m-date">{date}{sep}</span>'
    meta = f'<p class="meta">{meta_date}{name}</p>\n' if (meta_date or name) else ""

    notes, body_lang = r.localized_notes(lang)
    notice = ""
    if lang != ctx.langs[0] and body_lang == "en":
        notice = f'<p class="lang-note">{t("notes_in_english")}</p>\n'
    preview, rest = split_preview(notes)
    known = known_issues(notes)
    if known is not None:
        rest = [s for s in rest if s is not known]
    body = render_sections(preview, notes, level + 1).strip() or f'<p class="muted">{t("no_notes")}</p>'
    callout = ""
    if known is not None and known.nodes:
        callout = issues_callout(t, t("known_issues"),
                                 render_sections([Section(None, known.nodes)], notes, level + 1), body_lang) + "\n"
    more = ""
    rest_html = render_sections(rest, notes, level + 1).strip()
    if rest_html:
        more = (f'<details class="more"><summary>{t("read_more")}</summary>\n'
                f'<div class="notes" lang="{body_lang}">{rest_html}</div></details>\n')
    foot = f'<a class="btn" href="{esc(r.url)}">{icon("download")}{t("download")}</a>'
    if on_index:
        foot += (f'<a href="{page_href(ctx, lang, lang, source_page(ctx, src))}">'
                 f'{t("more_from_source", name=short_label(ctx, t, src))} {icon("arrow", "icon arrow")}</a>')
    return (f'<article class="card" id="{esc(r.anchor())}" data-game="{esc(src.get("color", r.source))}">\n'
            f'<div class="card-top">{top}{badge(t, r.channel)}</div>\n'
            f'<h{level} class="card-title"><span class="version">{esc(r.version)}</span></h{level}>\n'
            f'{meta}{notice}<div class="notes" lang="{body_lang}">{body}</div>\n{callout}{more}'
            f'<div class="card-foot">{foot}</div>\n</article>')


def filter_bar(ctx: Ctx, lang: str, page: str, target: str) -> str:
    t = ctx.tr[lang]
    chips = [f'<a class="chip all" href="{page_href(ctx, lang, lang, "index.html")}"'
             f'{CURRENT_PAGE if page == "index.html" else ""}>{t("filter_all")}</a>']
    for s in ctx.sources:
        chips.append(f'<a class="chip" data-game="{esc(s.get("color", s["id"]))}" '
                     f'href="{page_href(ctx, lang, lang, s["page"])}"{CURRENT_PAGE if page == s["page"] else ""}>'
                     f'<span class="code-tile" aria-hidden="true">{esc(s.get("tile", ""))}</span>'
                     f'<span class="label-long">{short_label(ctx, t, s)}</span></a>')
    seg = "".join(f'<button type="button" data-channel="{v}" aria-pressed="{"true" if v == "all" else "false"}">{label}</button>'
                  for v, label in (("all", t("filter_all")), ("stable", t("channel_stable")), ("beta", t("channel_beta"))))
    return (f'<div class="filters"><div class="wrap">\n'
            f'<nav class="chips" aria-label="{t("filter_game")}">{"".join(chips)}</nav>\n'
            f'<div class="seg" role="group" aria-label="{t("filter_channel")}" data-channel-filter data-target="{target}" '
            f'data-status="{t("filter_status", shown="{shown}", total="{total}")}" hidden>{seg}</div>\n'
            f'<p class="sr" aria-live="polite" data-filter-status="{target}"></p>\n</div></div>')


def render_index(ctx: Ctx, lang: str) -> str:
    t = ctx.tr[lang]
    releases = sort_releases([r for s in ctx.sources for r in ctx.releases[s["id"]]], ctx.order)
    groups: list = []
    for r in releases:
        ym = r.date[:7]
        if not groups or groups[-1][0] != ym:
            groups.append((ym, []))
        groups[-1][1].append(r)
    parts = []
    for ym, items in groups:
        y, m = (int(x) for x in ym.split("-"))
        heading = t("month_heading", month=t(f"month_name_{m}"), year=str(y))
        entries = []
        for r in items:
            src = ctx.source_by_id[r.source]
            day = int(r.date[8:10])
            entries.append(
                f'<li class="entry" data-game="{esc(src.get("color", r.source))}" data-channel="{r.channel}">'
                f'<div class="when" aria-hidden="true"><b>{day:02d}</b><span>{t(f"month_short_{int(r.date[5:7])}")}</span></div>'
                f'<div class="dot"></div>\n{card_html(ctx, lang, r, 3, True)}</li>')
        parts.append(f'<section class="month-group" aria-labelledby="m-{ym}">\n'
                     f'<div class="month"><h2 id="m-{ym}">{heading}</h2>'
                     f'<span>{t("release_count", count=str(len(items)))}</span></div>\n'
                     f'<ol class="timeline">\n' + "\n".join(entries) + "\n</ol>\n</section>")
    art = " has-art" if ctx.design.hero_art else ""
    keyline = "".join(f'<i data-game="{esc(s.get("color", s["id"]))}"></i>' for s in ctx.sources)
    hero = (f'<section class="hero{art}"><div class="wrap">\n'
            f'<h1>{esc(ctx.config["SITE_TITLE"])} <span class="sub"><span class="dash" aria-hidden="true">—</span> '
            f'{t("site_tagline")}</span></h1>\n<p>{t("index_intro")}</p>\n'
            f'<div class="keyline" aria-hidden="true">{keyline}</div>\n</div></section>')
    body = (f'{hero}\n{filter_bar(ctx, lang, "index.html", "timeline")}\n'
            f'<main id="main" tabindex="-1"><div class="wrap" id="timeline">\n'
            + ("\n".join(parts) if parts else f'<p class="muted">{t("no_releases")}</p>')
            + "\n</div></main>")
    return page_html(ctx, lang, "index.html", t("index_title"), t("index_description"), body, "index")


def render_source(ctx: Ctx, lang: str, src: dict) -> str:
    t = ctx.tr[lang]
    label = full_label(ctx, t, src)
    releases = ctx.releases[src["id"]]
    stable, beta = current_versions(releases)
    title = t("source_page_title", name=label)
    intro = t(src["intro_key"], name=label)
    game = esc(src.get("color", src["id"]))

    def stat(caption, r):
        if r is None:
            return (f'<div class="stat"><span>{caption}</span><b aria-hidden="true">—</b>'
                    f'<i class="sr">{t("none")}</i></div>')
        return f'<a class="stat" href="#{esc(r.anchor())}"><span>{caption}</span><b>{esc(r.version)}</b></a>'

    stats = (stat(t("stat_latest_stable"), stable) + stat(t("stat_latest_beta"), beta)
             + f'<div class="stat"><span>{t("stat_releases")}</span><b>{len(releases)}</b></div>')
    crumbs = (f'<nav class="crumbs" aria-label="{t("breadcrumb")}"><a href="{page_href(ctx, lang, lang, "index.html")}">'
              f'{t("nav_whats_new")}</a> / <span aria-current="page">{label}</span></nav>')
    hero = (f'<div class="game-hero" data-game="{game}">\n'
            f'<div class="bignum" aria-hidden="true">{esc(src.get("tile", ""))}</div>\n'
            f'<div><h1>{label}</h1>\n<p class="lede">{intro}</p>\n<div class="stats">{stats}</div></div>\n</div>')

    cards = "\n".join(f'<li data-channel="{r.channel}">{card_html(ctx, lang, r, 2, False)}</li>' for r in releases)
    main_col = (f'<ol class="cards" id="history">\n{cards}\n</ol>' if cards else f'<p class="muted">{t("no_releases")}</p>')
    for arch in ctx.archives.get(src["id"], []):
        old = ctx.releases[arch["id"]]
        if not old:
            continue
        repo_link = f'<a href="https://github.com/{esc(arch["repo"])}/releases">{esc(arch["repo"])}</a>'
        old_cards = "\n".join(f'<li data-channel="{r.channel}">{card_html(ctx, lang, r, 3, False)}</li>' for r in old)
        main_col += (f'\n<section class="archive" data-game="{esc(arch.get("color", arch["id"]))}" '
                     f'aria-labelledby="archive-{esc(arch["id"])}-h">\n'
                     f'<h2 id="archive-{esc(arch["id"])}-h">{t("older_releases")}</h2>\n'
                     f'<p>{t(arch["intro_key"], repo=repo_link)}</p>\n'
                     f'<details class="archive-list"><summary>{t(arch["summary_key"], count=str(len(old)))}</summary>\n'
                     f'<ol class="cards">\n{old_cards}\n</ol>\n</details>\n</section>')

    side = []
    if stable:
        notes, body_lang = stable.localized_notes(lang)
        section = known_issues(notes)
        if section and section.nodes:
            side.append(issues_callout(
                t, t("current_known_issues"), render_sections([Section(None, section.nodes)], notes, 3), body_lang,
                f'<p class="issues-from">{t("known_issues_from", name=label, version=esc(stable.version))}</p>\n'))
    ref_year = int(ctx.updated[:4])  # the data's date, not the clock, so builds stay reproducible
    vlist = "".join(f'<li><a href="#{esc(r.anchor())}"><span class="v">{esc(r.version)}</span>'
                    f'<span class="d"><time datetime="{esc(r.date)}" title="{t.date(r.date)}">'
                    f'{t.short_date(r.date, ref_year)}</time></span>'
                    f'{badge(t, r.channel, True)}</a></li>' for r in releases)
    if vlist:
        side.append(f'<section class="panel" aria-labelledby="versions-h"><h2 id="versions-h">{t("versions")}</h2>'
                    f'<ul class="vlist">{vlist}</ul></section>')
    others = "".join(
        f'<li><a href="{page_href(ctx, lang, lang, s["page"])}" data-game="{esc(s.get("color", s["id"]))}">'
        f'<span class="code-tile" aria-hidden="true">{esc(s.get("tile", ""))}</span>{full_label(ctx, t, s)}</a></li>'
        for s in ctx.sources if s["id"] != src["id"])
    side.append(f'<nav class="panel" aria-labelledby="others-h"><h2 id="others-h">{t("other_games")}</h2>'
                f'<ul class="glist">{others}</ul></nav>')

    body = (f'<main id="main" tabindex="-1" class="game-page" data-game="{game}"><div class="wrap">\n{crumbs}\n{hero}\n'
            f'<div class="game-layout">\n<div class="game-main">\n{main_col}\n</div>\n'
            f'<div class="side">\n' + "\n".join(side) + "\n</div>\n</div>\n</div></main>")
    return page_html(ctx, lang, src["page"], title, intro, body, src["id"])


def render_start(ctx: Ctx, lang: str) -> str:
    t = ctx.tr[lang]
    launcher = next((s for s in ctx.sources if s["id"] == "launcher"), None)
    stable = current_versions(ctx.releases[launcher["id"]])[0] if launcher else None
    zip_asset = next((a for a in (stable.assets if stable else []) if a["name"].lower().endswith(".zip")), None)
    repo = launcher["repo"] if launcher else ""
    release_url = stable.url if stable else f"https://github.com/{repo}/releases/latest"
    step1 = t("start_step1_body")
    if zip_asset:
        step1 += " " + t("start_zip_name", file=f'<code>{esc(zip_asset["name"])}</code>')
    step1 += (f'</p>\n<p class="step-links"><a class="btn" href="{esc(release_url)}">'
              f'{icon("download")}{t("start_download_button")}</a>')
    discord = esc(ctx.config.get("DISCORD_INVITE_URL") or "https://discord.gg/")
    steps = [
        ("start_step1_title", step1),
        ("start_step2_title", t("start_step2_body")),
        ("start_step3_title", t("start_step3_body")),
        ("start_step4_title", t("start_step4_body")),
        ("start_step5_title", t("start_step5_body", discord=f'<a href="{discord}">{t("footer_discord")}</a>')),
    ]
    items = "\n".join(f'<li class="card"><h2>{t(title)}</h2>\n<p>{body}</p></li>' for title, body in steps)
    games = "".join(
        f'<li><a href="{page_href(ctx, lang, lang, s["page"])}" data-game="{esc(s.get("color", s["id"]))}">'
        f'<span class="code-tile" aria-hidden="true">{esc(s.get("tile", ""))}</span>{full_label(ctx, t, s)}</a></li>'
        for s in ctx.sources)
    body = (f'<main id="main" tabindex="-1" class="start-page"><div class="wrap">\n'
            f'<h1>{t("start_title")}</h1>\n<p class="lede">{t("start_intro")}</p>\n'
            f'<ol class="steps">\n{items}\n</ol>\n'
            f'<p class="muted">{t("start_channels_note")}</p>\n'
            f'<section class="panel start-games" aria-labelledby="games-h"><h2 id="games-h">{t("start_games_heading")}</h2>'
            f'<ul class="glist">{games}</ul></section>\n</div></main>')
    return page_html(ctx, lang, "start.html", t("start_title"), t("start_description"), body, "start")


def render_online(ctx: Ctx, lang: str) -> str:
    t = ctx.tr[lang]
    discord = esc(ctx.config.get("DISCORD_INVITE_URL") or "https://discord.gg/")
    steps = [
        ("online_step1_title", t("online_step1_body")),
        ("online_step2_title", t("online_step2_body")),
        ("online_step3_title", t("online_step3_body")),
        ("online_step4_title", t("online_step4_body")),
        ("online_step5_title", t("online_step5_body", discord=f'<a href="{discord}">{t("footer_discord")}</a>')),
    ]
    items = "\n".join(f'<li class="card"><h2>{t(title)}</h2>\n<p>{body}</p></li>' for title, body in steps)
    body = (f'<main id="main" tabindex="-1" class="start-page"><div class="wrap">\n'
            f'<h1>{t("online_title")}</h1>\n<p class="lede">{t("online_intro")}</p>\n'
            f'<ol class="steps">\n{items}\n</ol>\n'
            f'<p class="muted">{t("online_more_note")}</p>\n</div></main>')
    return page_html(ctx, lang, "online.html", t("online_title"), t("online_description"), body, "online")


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def prepare_out(out: Path) -> None:
    if out.exists():
        if (out / BUILD_MARKER).exists():
            # Empty the folder but keep it: a local web server may be serving from it.
            for child in sorted(out.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        elif any(out.iterdir()):
            raise BuildError(f"{out} is not empty and was not made by this builder; refusing to overwrite")
    out.mkdir(parents=True, exist_ok=True)
    (out / BUILD_MARKER).write_text("generated by tools/build.py\n", encoding="utf-8", newline="\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def strip_fallback_tokens(css: str) -> str:
    """Drop the fallback copy of the tokens when tokens.css is imported."""
    return re.sub(r"/\* fallback-tokens:start.*?/\* fallback-tokens:end \*/\n?", "", css, flags=re.S)


def build(config: dict, data: dict, fetched_at: str | None, out: Path, design_dir: Path,
          i18n_dir: Path, report: list, translations: Path = ROOT / "translations") -> dict:
    owner = config["OWNER"]
    langs = config["languages"]
    tr = load_i18n(i18n_dir, langs)

    active = enabled_sources(config)
    releases = {}
    for src in active:
        releases[src["id"]] = select_releases(src, data.get(src["id"], []), owner, report)
        for release in releases[src["id"]]:
            for lang in langs[1:]:
                notes = translated_notes(translations, lang, src["repo"], release.tag)
                if notes is not None:
                    release.translations[lang] = notes

    sources = [s for s in active if not s.get("archive_for")]
    archives = {}
    for s in active:
        if s.get("archive_for"):
            archives.setdefault(s["archive_for"], []).append(s)

    all_dates = [r.date for rs in releases.values() for r in rs]
    updated = (fetched_at or "")[:10] or (max(all_dates) if all_dates else "1970-01-01")

    ctx = Ctx(config, sources, archives, releases, scan_design(design_dir), updated, langs, tr)
    ctx.source_by_id = {s["id"]: s for s in active}
    ctx.order = {s["id"]: i for i, s in enumerate(active)}

    prepare_out(out)
    pages = []
    for lang in langs:
        base = out / lang_dir(ctx, lang)
        rendered = [("index.html", render_index(ctx, lang)), ("start.html", render_start(ctx, lang)),
                    ("online.html", render_online(ctx, lang))]
        rendered += [(s["page"], render_source(ctx, lang, s)) for s in sources]
        for name, text in rendered:
            write_text(base / name, text)
            pages.append(f"{lang_dir(ctx, lang)}{name}")

    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    if ctx.design.tokens:
        css = '@import url("tokens.css");\n' + strip_fallback_tokens(css)
    write_text(out / "style.css", css)
    write_text(out / "site.js", (STATIC_DIR / "site.js").read_text(encoding="utf-8"))
    for src_path, rel in ctx.design.copies:
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src_path.read_bytes())

    return {
        "pages": pages,
        "counts": {sid: len(items) for sid, items in releases.items()},
        "design": ctx.design,
    }


def load_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="render from the cache without fetching")
    ap.add_argument("--out", default=str(ROOT / "site"), help="output folder (default ./site)")
    ap.add_argument("--cache", default=str(ROOT / "cache"), help="cache folder (default ./cache)")
    ap.add_argument("--config", default=str(ROOT / "site.json"), help="config file (default ./site.json)")
    ap.add_argument("--design", default=str(ROOT / "design"), help="design assets folder (default ./design)")
    ap.add_argument("--i18n", default=str(ROOT / "i18n"), help="translations folder (default ./i18n)")
    ap.add_argument("--translations", type=Path, default=ROOT / "translations", help="release translations folder")
    ap.add_argument("--check-translations", action="store_true",
                    help="list cached releases missing translated notes without fetching or building")
    ap.add_argument("--language", default="es", help="language to check (default es)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    report: list = []
    try:
        config = load_config(Path(args.config))
        cache_dir = Path(args.cache)
        if not args.offline and not args.check_translations:
            fetch_all(config, cache_dir)
        data, fetched_at = load_cache(config, cache_dir, report)
        if args.check_translations:
            lang = args.language
            if lang not in config["languages"][1:]:
                raise BuildError(f"unknown translation language: {lang}")
            missing = []
            for src in enabled_sources(config):
                for release in select_releases(src, data[src["id"]], config["OWNER"], report):
                    if translated_notes(args.translations, lang, src["repo"], release.tag) is None:
                        missing.append(f"{src['repo']} {release.tag}")
            for line in report + missing:
                print(line)
            name = "Spanish" if lang == "es" else lang
            print(f"{len(missing)} missing {name} translations")
            return 0
        out = Path(args.out)
        result = build(config, data, fetched_at, out, Path(args.design), Path(args.i18n), report, args.translations)
    except BuildError as e:
        print(f"build failed: {e}", file=sys.stderr)
        return 1
    if not args.quiet:
        for line in report:
            print(line)
        for sid, n in result["counts"].items():
            print(f"{sid}: {n} releases")
        print(f"{len(result['pages'])} pages, {dir_size(out):,} bytes in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
