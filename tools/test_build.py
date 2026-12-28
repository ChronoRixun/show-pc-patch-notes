"""Tests for tools/build.py. Standard library only.

    py -3.11 -m unittest discover -s tools -p "test_*.py" -v
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import zlib
import struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_CACHE = Path(__file__).resolve().parent / "fixtures" / "cache"
CONFIG = ROOT / "site.json"
I18N = ROOT / "i18n"
LANGS = json.loads(CONFIG.read_text(encoding="utf-8"))["languages"]
PAGES = ["index.html", "start.html", "online.html", "launcher.html", "show20.html", "show23.html", "show24.html",
         "show26.html"]


def tiny_png(width=4, height=2) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def run_build(out: Path, design: Path | None = None, i18n: Path = I18N, extra=()) -> int:
    args = ["--offline", "--quiet", "--cache", str(FIXTURE_CACHE), "--out", str(out),
            "--config", str(CONFIG), "--i18n", str(i18n), "--translations", str(out.parent / "translations"),
            "--design", str(design if design else out.parent / "no-design")]
    return build.main(args + list(extra))


class SanitizerTests(unittest.TestCase):
    def test_script_and_contents_removed(self):
        out = build.sanitize("<p>a<script>alert('x')</script>b</p><SCRIPT>bad()</SCRIPT>")
        self.assertEqual(out, "<p>ab</p>")

    def test_event_handlers_removed(self):
        out = build.sanitize('<p onclick="x()">t <a href="https://e.org" onmouseover="y()">l</a></p>')
        self.assertEqual(out, '<p>t <a href="https://e.org">l</a></p>')
        self.assertNotIn("on", re.sub(r">[^<]*<", "><", out).replace("https", ""))

    def test_javascript_and_other_urls_removed(self):
        for href in ("javascript:alert(1)", " JavaScript:alert(1)", "jav&#x61;script:alert(1)",
                     "data:text/html,hi", "vbscript:x", "#anchor", "/relative", "//evil.example/x",
                     "https://e.org/&quot;onclick=", "java\tscript:alert(1)"):
            out = build.sanitize(f'<p><a href="{href}">x</a></p>')
            self.assertEqual(out, "<p>x</p>", href)
        self.assertEqual(build.sanitize('<a href="http://e.org/a?b=1&amp;c=2">x</a>'),
                         '<a href="http://e.org/a?b=1&amp;c=2">x</a>')

    def test_dangerous_containers_dropped(self):
        html_in = ('<p>keep</p><style>p{}</style><iframe src="https://e.org">i</iframe>'
                   '<svg><script>x</script><text>s</text></svg><img src=x onerror=alert(1)>'
                   '<object data="x">o</object><form><input value=v><button>b</button></form>'
                   '<template><p>t</p></template>')
        self.assertEqual(build.sanitize(html_in), "<p>keep</p>")

    def test_unknown_tags_unwrapped_and_attributes_stripped(self):
        out = build.sanitize('<div class="markdown-heading"><h2 id="x" class="h">Title</h2>'
                             '<a id="t" class="anchor" href="#t"></a></div><p><span style="c">t</span>'
                             '<b>b</b> <tt>tt</tt><sup>1</sup></p>')
        self.assertEqual(out, "<h2>Title</h2><p>t<strong>b</strong> <code>tt</code>1</p>")

    def test_allowed_subset_kept_and_text_escaped(self):
        html_in = ("<table><thead><tr><th align=\"right\">A</th></tr></thead><tbody><tr><td>1 &lt; 2</td>"
                   "</tr></tbody></table><blockquote><p>q</p></blockquote><pre><code>x</code></pre><hr><br>")
        self.assertEqual(build.sanitize(html_in),
                         "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>1 &lt; 2</td></tr></tbody>"
                         "</table><blockquote><p>q</p></blockquote><pre><code>x</code></pre><hr><br>")

    def test_unclosed_dangerous_tag_drops_the_rest(self):
        self.assertEqual(build.sanitize("<p>ok</p><script>never closed <p>x</p>"), "<p>ok</p>")


class NotesTests(unittest.TestCase):
    def test_known_issues_from_real_heading(self):
        notes = build.parse_notes("<p>i</p><h2>New in 1</h2><ul><li>n</li></ul>"
                                  "<h2>Known limitations</h2><ul><li>k1</li></ul><h2>Source</h2><p>s</p>")
        sec = build.known_issues(notes)
        self.assertIsNotNone(sec)
        self.assertEqual(sec.title, "Known limitations")
        self.assertEqual(build.render_nodes(sec.nodes), "<ul><li>k1</li></ul>")

    def test_known_issues_from_bold_paragraph(self):
        notes = build.parse_notes("<p>i</p><p><strong>New</strong></p><ul><li>n</li></ul>"
                                  "<p><strong>Known issues:</strong></p><ul><li>k</li></ul><p>tail</p>")
        sec = build.known_issues(notes)
        self.assertEqual(sec.title, "Known issues")
        self.assertIn("<li>k</li>", build.render_nodes(sec.nodes))
        self.assertIn("<p>tail</p>", build.render_nodes(sec.nodes))

    def test_known_issues_absent(self):
        self.assertIsNone(build.known_issues(build.parse_notes("<h2>What's new</h2><p>x</p>")))
        self.assertIsNone(build.known_issues(build.parse_notes("<p>Unknown things happen.</p>")))
        # A long bold sentence is not a heading.
        notes = build.parse_notes("<p><strong>Known to work on 0.1.2. Stay there.</strong></p><ul><li>a</li></ul>")
        self.assertIsNone(build.known_issues(notes))

    def test_preview_picks_change_section(self):
        notes = build.parse_notes("<p>intro</p><h2>Downloads</h2><p>d</p><h2>New in 0.1.11</h2><p>n</p>"
                                  "<h2>Known limitations</h2><p>k</p>")
        preview, rest = build.split_preview(notes)
        self.assertEqual([s.title for s in preview], [None, "New in 0.1.11"])
        self.assertEqual([s.title for s in rest], ["Downloads", "Known limitations"])

    def test_heading_levels_shift_under_entry(self):
        notes = build.parse_notes("<h2>What's new</h2><h3>Sub</h3><p>x</p>")
        html_out = build.render_sections(notes.sections, notes, 3)
        self.assertEqual(html_out, "<h3>What&#x27;s new</h3>".replace("&#x27;", "'") + "<h4>Sub</h4><p>x</p>")


class ReleaseTests(unittest.TestCase):
    def mk(self, tag, published, pre=False, source="s"):
        return build.Release(source, tag, build.version_from_tag(tag), tag, build.channel_of({"prerelease": pre}),
                             published, "https://e.org", build.parse_notes(""), [])

    def test_channel_detection(self):
        self.assertEqual(build.channel_of({"prerelease": True}), "beta")
        self.assertEqual(build.channel_of({"prerelease": False}), "stable")
        self.assertEqual(build.channel_of({}), "stable")

    def test_version_order(self):
        vk = build.version_key
        self.assertGreater(vk("0.3.0-beta.7"), vk("0.2.17"))
        self.assertGreater(vk("0.1.6"), vk("0.1.6-beta.3"))
        self.assertGreater(vk("0.3.0-beta.10"), vk("0.3.0-beta.9"))
        self.assertGreater(vk("0.1.11"), vk("0.1.9"))
        self.assertEqual(build.version_from_tag("set-v0.2.17"), "0.2.17")
        self.assertEqual(build.version_from_tag("v1.6.3"), "1.6.3")

    def test_sort_newest_first_with_stable_ties(self):
        a = self.mk("set-v0.2.17", "2026-12-06T02:28:54Z")
        b = self.mk("set-v0.3.0-beta.7", "2026-12-06T02:28:58Z", pre=True)
        c = self.mk("set-v0.2.16", "2026-12-05T20:52:35Z")
        d = self.mk("v1.0.0", "2026-12-05T20:52:35Z", source="launcher")
        order = {"launcher": 0, "s": 1}
        self.assertEqual([r.tag for r in build.sort_releases([c, a, d, b], order)],
                         ["set-v0.3.0-beta.7", "set-v0.2.17", "v1.0.0", "set-v0.2.16"])
        self.assertEqual(build.sort_releases([c, a, d, b], order), build.sort_releases([b, d, a, c], order))

    def test_current_versions(self):
        st = self.mk("v0.1.11", "2026-12-06T00:00:00Z")
        old_beta = self.mk("v0.1.6", "2026-12-03T00:00:00Z", pre=True)
        self.assertEqual(build.current_versions([st, old_beta]), (st, None))
        new_beta = self.mk("set-v0.1.6-beta.3", "2026-12-06T01:00:00Z", pre=True)
        st2 = self.mk("set-v0.1.5", "2026-12-05T00:00:00Z")
        self.assertEqual(build.current_versions([st2, new_beta]), (st2, new_beta))

    def test_select_skips_foreign_authors_tags_and_drafts(self):
        report = []
        src = {"id": "x", "repo": "o/r", "tag_pattern": r"^set-v\d"}
        raw = [
            {"tag_name": "set-v1.0.0", "published_at": "2026-01-02T00:00:00Z", "author": {"login": "me"}},
            {"tag_name": "set-v0.9.0", "published_at": "2026-01-01T00:00:00Z", "author": {"login": "other"}},
            {"tag_name": "v2.0.0", "published_at": "2026-01-03T00:00:00Z", "author": {"login": "me"}},
            {"tag_name": "set-v3.0.0", "published_at": "2026-01-04T00:00:00Z", "author": {"login": "me"}, "draft": True},
        ]
        kept = build.select_releases(src, raw, "me", report)
        self.assertEqual([r.tag for r in kept], ["set-v1.0.0"])
        self.assertEqual(len(report), 3)


class I18nTests(unittest.TestCase):
    def test_all_languages_have_the_english_keys(self):
        en = json.loads((I18N / "en.json").read_text(encoding="utf-8"))
        for lang in LANGS:
            table = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(table), sorted(en), lang)
            for key, value in table.items():
                self.assertTrue(isinstance(value, str) and value.strip(), f"{lang}.{key}")
                self.assertEqual(sorted(re.findall(r"\{(\w+)\}", value)),
                                 sorted(re.findall(r"\{(\w+)\}", en[key])), f"placeholders {lang}.{key}")

    def test_missing_key_fails(self):
        t = build.Translator("xx", {"a": "A"})
        with self.assertRaises(build.MissingTranslation):
            t("b")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for lang in LANGS:
                shutil.copy(I18N / f"{lang}.json", tmp / f"{lang}.json")
            es = json.loads((tmp / "es.json").read_text(encoding="utf-8"))
            del es["read_more"]
            (tmp / "es.json").write_text(json.dumps(es), encoding="utf-8")
            with self.assertRaises(build.MissingTranslation):
                build.load_i18n(tmp, LANGS)
            self.assertEqual(run_build(tmp / "out", i18n=tmp), 1)

    def test_localized_dates(self):
        tables = build.load_i18n(I18N, LANGS)
        self.assertEqual(tables["en"].date("2026-12-06"), "December 6, 2026")
        self.assertEqual(tables["es"].date("2026-12-06"), "6 de diciembre de 2026")
        self.assertEqual(tables["fr"].date("2026-12-01"), "1er décembre 2026")
        self.assertEqual(tables["ru"].date("2026-12-06"), "6 декабря 2026 г.")
        self.assertEqual(tables["ko"].date("2026-12-06"), "2026년 12월 6일")
        self.assertEqual(tables["pt"].date("2026-12-06"), "6 de dezembro de 2026")
        self.assertEqual(tables["pt"].date("2026-12-01"), "1º de dezembro de 2026")

    def test_short_dates_add_the_year_only_when_needed(self):
        tables = build.load_i18n(I18N, LANGS)
        self.assertEqual(tables["en"].short_date("2026-12-06", 2026), "Dec 6")
        self.assertEqual(tables["en"].short_date("2025-12-06", 2026), "Dec 6, 2025")
        self.assertEqual(tables["es"].short_date("2026-12-06", 2026), "6 dic")
        self.assertEqual(tables["fr"].short_date("2026-12-06", 2026), "6 déc.")
        self.assertEqual(tables["ru"].short_date("2026-12-06", 2026), "6 дек.")
        self.assertEqual(tables["ko"].short_date("2026-12-06", 2026), "12월 6일")
        self.assertEqual(tables["ko"].short_date("2025-12-06", 2026), "2025년 12월 6일")
        self.assertEqual(tables["pt"].short_date("2026-12-06", 2026), "6 de dez")
        self.assertEqual(tables["pt"].short_date("2025-12-06", 2026), "6 de dez de 2025")

    def test_start_page_uses_launcher_labels(self):
        # Labels as the launcher's own UI shows them (show-pc-launcher i18n.js).
        tables = build.load_i18n(I18N, LANGS)
        expected = {"es": ("Configurar", "Gestionar actualizaciones"),
                    "fr": ("Configurer", "Gérer les mises à jour"),
                    "ru": ("«Настроить»", "Управление обновлениями"),
                    "ko": ("(Set up)", "Manage updates"),
                    "pt": ("(Set up)", "Manage updates")}
        for lang, (setup, updates) in expected.items():
            self.assertIn(setup, tables[lang].raw("start_step2_body"), lang)
            self.assertIn(updates, tables[lang].raw("start_step4_body"), lang)

    def test_online_keys_in_every_language(self):
        en = json.loads((I18N / "en.json").read_text(encoding="utf-8"))
        keys = ["nav_online", "online_title", "online_description", "online_intro", "online_more_note"]
        keys += [f"online_step{i}_{part}" for i in range(1, 6) for part in ("title", "body")]
        for key in keys:
            self.assertIn(key, en)
        for lang in LANGS:
            table = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
            for key in keys:
                self.assertTrue(table.get(key, "").strip(), f"{lang}.{key}")

    def test_online_page_uses_launcher_labels(self):
        # Labels as the launcher's own UI shows them (show-pc-launcher i18n.js).
        tables = build.load_i18n(I18N, LANGS)
        expected = {"es": ("«Jugar en línea»", "«Juego en línea»", "«Guardar registros para soporte»", "Importar caras"),
                    "fr": ("« Jouer en ligne »", "« Jeu en ligne »", "« Enregistrer les journaux pour l'assistance »",
                           "Importer les visages"),
                    "ru": ("«Играть по сети»", "«Игра по сети»", "«Сохранить журналы для поддержки»",
                           "Импортировать лица")}
        for lang, (switch, section, logs, faces) in expected.items():
            step2 = tables[lang].raw("online_step2_body")
            self.assertIn(switch, step2, lang)
            self.assertIn(section, step2, lang)
            self.assertIn(logs, tables[lang].raw("online_step5_body"), lang)
            self.assertIn(faces, tables[lang].raw("online_step4_body"), lang)
        self.assertIn("Play online", tables["ko"].raw("online_step2_body"))
        self.assertIn("Save logs for support", tables["ko"].raw("online_step5_body"))
        pt = tables["pt"]
        for step, labels in ((2, ("Play online", "Online play", "Offline mode", "Play")),
                             (3, ("Settings",)), (4, ("Mods → Import faces",)),
                             (5, ("Support", "Save logs for support"))):
            for label in labels:
                self.assertIn(label, pt.raw(f"online_step{step}_body"))


class ReleaseTranslationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "site"
        self.directory = self.root / "translations" / "es" / "ChronoRixun__show26-pc"
        self.directory.mkdir(parents=True)
        self.translation = self.directory / "v0.1.2.html"
        self.translation.write_text(
            "<h2>Descargas</h2><p>Archivos.</p><h2>Novedades de 0.1.2</h2><p>Cambio de Show 26.</p>"
            "<script>unsafe()</script><h2>Limitaciones conocidas</h2><p>Puede ir lento.</p>", encoding="utf-8")

    def test_spanish_preview_details_and_known_issues(self):
        self.assertEqual(run_build(self.out), 0)
        for page in ("index.html", "show26.html"):
            text = (self.out / "es" / page).read_text(encoding="utf-8")
            card = text.split('id="show26-0.1.2"', 1)[1].split("</article>", 1)[0]
            preview, details = card.split("<details", 1)
            self.assertIn('class="notes" lang="es"', preview)
            self.assertIn("Cambio de Show 26.", preview)
            self.assertIn("Archivos.", details)
            self.assertIn('class="issues-body" lang="es"', card)
            self.assertEqual(text.count("Puede ir lento."), 2 if page == "show26.html" else 1)
            for unwanted in ("Show 26 change.", "unsafe()", 'class="lang-note"'):
                self.assertNotIn(unwanted, card)
            for lang in ("", *LANGS[2:]):
                other = (self.out / lang / page).read_text(encoding="utf-8")
                self.assertIn("Show 26 change.", other)
                self.assertNotIn("Cambio de Show 26.", other)

    def test_french_preview_and_per_card_fallback(self):
        self.assertEqual(run_build(self.out), 0)
        spanish = (self.out / "es/show26.html").read_bytes()
        directory = self.directory.parent.parent / "fr" / self.directory.name
        directory.mkdir(parents=True)
        (directory / self.translation.name).write_text(
            "<h2>Fichiers</h2><p>Archive.</p><h2>Nouveautés</h2><p>Changement.</p>"
            "<script>unsafe()</script><h2>Problèmes connus</h2><p>Retard.</p>", encoding="utf-8")
        self.assertEqual(run_build(self.out), 0)
        self.assertEqual((self.out / "es/show26.html").read_bytes(), spanish)
        page = (self.out / "fr/show26.html").read_text(encoding="utf-8")
        card = page.split('id="show26-0.1.2"', 1)[1].split("</article>", 1)[0]
        preview, details = card.split("<details", 1)
        self.assertIn('class="notes" lang="fr"', preview)
        self.assertIn("Changement.", preview)
        self.assertIn("Archive.", details)
        self.assertIn('class="issues-body" lang="fr"', card)
        self.assertNotIn("unsafe()", card)
        self.assertNotIn('class="lang-note"', card)
        self.assertEqual(page.count('class="lang-note"'), 1)
        missing = page.split('id="show26-0.1.1"', 1)[1].split("</article>", 1)[0]
        self.assertIn('class="lang-note"', missing)
        self.assertIn('<div class="notes" lang="en"><p>Old beta.</p>', missing)

    def test_portuguese_preview_and_known_issues(self):
        directory = self.directory.parent.parent / "pt" / self.directory.name
        directory.mkdir(parents=True)
        for changes, issues in (("Novidades", "Problemas conhecidos"),
                                ("Correções", "Limitações conhecidas")):
            with self.subTest(changes=changes, issues=issues):
                (directory / self.translation.name).write_text(
                    f"<h2>Arquivos</h2><p>Pacote.</p><h2>{changes}</h2><p>Mudança.</p>"
                    f"<h2>{issues}</h2><p>Atraso.</p>", encoding="utf-8")
                self.assertEqual(run_build(self.out), 0)
                page = (self.out / "pt/show26.html").read_text(encoding="utf-8")
                card = page.split('id="show26-0.1.2"', 1)[1].split("</article>", 1)[0]
                preview, details = card.split("<details", 1)
                self.assertIn("Mudança.", preview)
                self.assertIn("Pacote.", details)
                self.assertIn('class="issues-body" lang="pt"', card)
                self.assertEqual(page.count("Atraso."), 2)
                self.assertNotIn('class="lang-note"', card)
                self.assertEqual(page.count('class="lang-note"'), 1)

    def test_korean_known_issues(self):
        directory = self.directory.parent.parent / "ko" / self.directory.name
        directory.mkdir(parents=True)
        (directory / self.translation.name).write_text(
            "<h2>수정 사항</h2><p>수정.</p><h2>알려진 제한 사항</h2><p>지연.</p>", encoding="utf-8")
        self.assertEqual(run_build(self.out), 0)
        page = (self.out / "ko/show26.html").read_text(encoding="utf-8")
        self.assertEqual(page.count('class="issues-body" lang="ko"'), 2)
        self.assertEqual(page.count("지연."), 2)

    def test_spanish_fallback_only_on_missing_card(self):
        self.assertEqual(run_build(self.out), 0)
        page = (self.out / "es/show26.html").read_text(encoding="utf-8")
        note = "Notas en inglés por ahora; traducción en camino."
        self.assertEqual(page.count(note), 1)
        missing = page.split('id="show26-0.1.1"', 1)[1].split("</article>", 1)[0]
        self.assertIn(note, missing)
        self.assertIn('<div class="notes" lang="en"><p>Old beta.</p>', missing)

    def test_check_translations_uses_cache_and_includes_archive(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(build.main(["--check-translations", "--cache", str(FIXTURE_CACHE),
                                         "--translations", str(self.root / "translations"),
                                         "--out", str(self.out)]), 0)
        self.assertFalse(self.out.exists())
        self.assertIn("ChronoRixun/show26-pc v0.1.1", output.getvalue())
        self.assertIn("ChronoRixun/show23-pc-launcher v0.2.0", output.getvalue())
        self.assertNotIn("ChronoRixun/show26-pc v0.1.2", output.getvalue())

        self.assertRegex(output.getvalue(), r"\d+ missing Spanish translations\n$")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(build.main(["--check-translations", "--language", "fr",
                                         "--cache", str(FIXTURE_CACHE),
                                         "--translations", str(self.root / "translations")]), 0)
        self.assertIn("ChronoRixun/show26-pc v0.1.2", output.getvalue())
        self.assertRegex(output.getvalue(), r"\d+ missing fr translations\n$")

    def test_hash_tables_are_identical(self):
        # Every table row with a SHA-256 has to be there, in the same order, with the same hash and the same numbers (version, size).
        # Headings and other tables may be translated.
        def hash_rows(page):
            rows = re.findall(r"<tr\b.*?</tr>", "".join(re.findall(r"<table\b.*?</table>", page, re.S)), re.S)
            return [re.findall(r"[0-9a-f]{64}|\d+", re.sub(r"<[^>]+>", " ", row)) for row in rows if re.search(r"\b[0-9a-f]{64}\b", row)]

        # Compare the actual translations with their English bodies when a cache is present.
        # A fresh checkout only has the fixture, so also exercise the rendering path below.
        pages = tables = 0
        for source in build.load_config(CONFIG)["sources"]:
            cache = build.cache_file(ROOT / "cache", source["repo"])
            if not cache.exists():
                continue
            for raw in json.loads(cache.read_text(encoding="utf-8")):
                path = ROOT / "translations/es" / cache.stem / (raw["tag_name"] + ".html")
                if path.is_file():
                    rows = hash_rows(raw["body_html"] or "")
                    self.assertEqual(rows, hash_rows(path.read_text(encoding="utf-8")), path)
                    pages += 1
                    tables += bool(rows)
        print(f"\nDownload tables compared: {tables} on {pages} translated pages", file=sys.stderr)
        if (ROOT / "cache").exists():
            self.assertGreater(tables, 0)

        cache = self.root / "cache"
        shutil.copytree(FIXTURE_CACHE, cache)
        path = cache / "ChronoRixun__show26-pc.json"
        releases = json.loads(path.read_text(encoding="utf-8"))
        table = "<table><tr><th>SHA-256</th></tr><tr><td><code>" + "ab" * 32 + "</code></td></tr></table>"
        releases[0]["body_html"] += table
        build.write_json(path, releases)
        self.translation.write_text("<p>Descargas</p>" + table, encoding="utf-8")
        self.assertEqual(run_build(self.out, extra=["--cache", str(cache)]), 0)
        for lang in ("", "es"):
            self.assertIn(table.encode(), (self.out / lang / "show26.html").read_bytes())


class SourceAvailabilityTests(unittest.TestCase):
    def test_release_source_availability(self):
        sources = {source["id"]: source for source in build.load_config(CONFIG)["sources"]}
        self.assertIs(sources["show21"]["enabled"], True)
        self.assertIs(sources["show22"]["enabled"], True)
        self.assertIs(sources["show24ic"]["enabled"], True)

    def test_disabled_sources_do_not_render_until_enabled(self):
        config = build.load_config(CONFIG)
        source = {
            "id": "synthetic",
            "label": "Synthetic",
            "full_name": "Synthetic Game",
            "intro_key": "source_intro_game",
            "repo": f'{config["OWNER"]}/synthetic',
            "tag_pattern": r"^set-v\d",
            "page": "synthetic.html",
            "tile": "S",
            "color": "24",
            "enabled": False,
        }
        config["sources"].append(source)
        release = {
            "tag_name": "set-v0.1.0",
            "author": {"login": config["OWNER"]},
            "published_at": "2026-12-17T12:00:00Z",
            "body_html": "<p>Synthetic first release.</p>",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, out, config_path = root / "cache", root / "site", root / "site.json"
            build.write_json(build.cache_file(cache, source["repo"]), [release])
            args = ["--cache", str(cache), "--config", str(config_path)]

            for enabled in (False, True):
                with self.subTest(enabled=enabled):
                    source["enabled"] = enabled
                    build.write_json(config_path, config)
                    self.assertEqual(run_build(out, extra=args), 0)

                    for lang in LANGS:
                        base = out if lang == LANGS[0] else out / lang
                        home = (base / "index.html").read_text(encoding="utf-8")
                        nav = home.split('<nav class="nav"', 1)[1].split("</nav>", 1)[0]
                        page = base / source["page"]
                        anchor = f'id="{source["id"]}-0.1.0"'
                        self.assertEqual(page.is_file(), enabled, page)
                        self.assertEqual(f'href="{source["page"]}"' in nav, enabled, page)
                        self.assertEqual(anchor in home, enabled, page)
                        if enabled:
                            self.assertIn(anchor, page.read_text(encoding="utf-8"))


class OfflineBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.out = cls.tmp / "site"
        assert run_build(cls.out) == 0
        cls.tables = build.load_i18n(I18N, LANGS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, lang, name):
        prefix = "" if lang == LANGS[0] else f"{lang}/"
        return (self.out / prefix / name).read_text(encoding="utf-8")

    def test_every_page_in_every_language(self):
        self.assertEqual(LANGS, ["en", "es", "fr", "ru", "ko", "pt"])
        self.assertEqual(self.tables["pt"].raw("html_lang"), "pt-BR")
        self.assertEqual(self.tables["pt"].raw("og_locale"), "pt_BR")
        for lang in LANGS:
            for name in PAGES:
                text = self.page(lang, name)
                self.assertIn(f'<html lang="{self.tables[lang].raw("html_lang")}"', text)
                self.assertIn('data-langs="en es fr ru ko pt"', text)
                self.assertIn(f'<meta property="og:locale" content="{self.tables[lang].raw("og_locale")}">', text)
        for name in ("style.css", "site.js"):
            self.assertTrue((self.out / name).exists())
        self.assertFalse((self.out / "tokens.css").exists())
        self.assertNotIn("@import", (self.out / "style.css").read_text(encoding="utf-8"))

    def test_hreflang_links_complete(self):
        site = json.loads(CONFIG.read_text(encoding="utf-8"))["SITE_URL"]
        locales = [self.tables[lang].raw("html_lang") for lang in LANGS]
        for lang in LANGS:
            for name in PAGES:
                text = self.page(lang, name)
                links = dict(re.findall(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)">', text))
                self.assertEqual(sorted(links), sorted(locales + ["x-default"]), f"{lang}/{name}")
                tail = "" if name == "index.html" else name
                for other in LANGS:
                    want = site + ("" if other == LANGS[0] else f"{other}/") + tail
                    self.assertEqual(links[self.tables[other].raw("html_lang")], want)
                self.assertEqual(links["x-default"], links[locales[0]])
                # The visible selector links to the same page in each language.
                sel = re.findall(r'<a href="([^"]+)" hreflang="([^"]+)" lang="\2" data-lang="(\w+)"', text)
                self.assertEqual([h for _, h, _ in sel], locales)
                self.assertEqual([code for _, _, code in sel], LANGS)
                for href, _, other in sel:
                    target = (self.out / ("" if lang == LANGS[0] else lang) / href).resolve()
                    expected = (self.out / ("" if other == LANGS[0] else other) / name).resolve()
                    self.assertEqual(target, expected)

    def test_chrome_is_translated(self):
        en = self.tables["en"]
        for lang in LANGS:
            t = self.tables[lang]
            for name in PAGES:
                text = self.page(lang, name)
                for key in ("footer_disclaimer", "skip_to_content", "nav_whats_new", "nav_start_here",
                            "footer_discord", "language_label"):
                    self.assertIn(t(key), text, f"{lang}/{name} {key}")
                if lang != LANGS[0]:
                    for key in ("footer_disclaimer", "skip_to_content", "nav_start_here", "language_label"):
                        if en(key) != t(key):
                            self.assertNotIn(en(key), text, f"English {key} on {lang}/{name}")
                self.assertIsNone(re.search(r"\{[a-z_]+\}", re.sub(r'data-status="[^"]*"', "", text)),
                                  f"unfilled placeholder in {lang}/{name}")

    def test_notice_per_untranslated_card(self):
        for name in PAGES:
            self.assertNotIn('class="lang-note"', self.page("en", name))
            for lang in LANGS[1:]:
                text = self.page(lang, name)
                self.assertEqual(text.count(self.tables[lang]("notes_in_english")), text.count("<article"))
                self.assertNotIn('class="lang-note"', re.sub(r"<article.*?</article>", "", text, flags=re.S))

    def test_unsafe_content_never_reaches_pages(self):
        for path in self.out.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            body = text.split("<body>", 1)[1]
            self.assertNotIn("<script", body, path)
            self.assertNotIn("javascript:", text.lower(), path)
            self.assertIsNone(re.search(r"\son\w+=", text), path)
            self.assertNotIn("<img", text.replace('<img src="assets/', "").replace('<img src="../assets/', ""), path)
        show23 = self.page("en", "show23.html")
        self.assertIn('<a href="https://example.org/ok">good link</a>', show23)
        self.assertIn("bad link", show23)
        self.assertIn("kept text", show23)

    def test_timeline_order_and_filters(self):
        text = self.page("en", "index.html")
        ids = re.findall(r'<article class="card" id="([^"]+)"', text)
        # Same timestamp: config order breaks the tie (launcher before Show 23 before Show 26).
        self.assertEqual(ids, ["launcher-1.1.0", "show23-0.3.0-beta.2", "show23-0.2.1", "show23-0.3.0-beta.1",
                               "show26-0.1.2", "show24-0.1.0", "show26-0.1.1", "show20-0.1.0",
                               "launcher-1.0.0"])
        self.assertEqual(re.findall(r'<h2 id="m-([0-9-]+)">([^<]+)</h2>', text),
                         [("2026-11", "November 2026")])
        self.assertNotIn("show23-old-launcher", text)  # archive only on the Show 23 page
        self.assertIn('data-channel-filter data-target="timeline"', text)
        for page in ("launcher.html", "show20.html", "show23.html", "show24.html", "show26.html"):
            self.assertIn(f'href="{page}"', text.split('class="chips"', 1)[1].split("</nav>", 1)[0])

    def test_source_pages(self):
        stat_re = r'<a class="stat" href="#[^"]+"><span>[^<]+</span><b>([^<]+)</b></a>'
        current = 'aria-label="Current known issues"'
        s23 = self.page("en", "show23.html")
        self.assertEqual(re.findall(stat_re, s23), ["0.2.1", "0.3.0-beta.2"])
        self.assertNotIn(current, s23)
        self.assertIn("show23-old-launcher-0.2.0", s23)
        self.assertIn("ChronoRixun/show23-pc-launcher", s23)
        self.assertNotIn("v9.9.9", s23)
        self.assertNotIn("0.4.0", s23)

        s26 = self.page("en", "show26.html")
        self.assertEqual(re.findall(stat_re, s26), ["0.1.2"])  # the 0.1.1 beta is older than the stable
        self.assertIn('<b aria-hidden="true">—</b><i class="sr">None</i>', s26)
        known = s26.split(current, 1)[1].split("</aside>", 1)[0]
        self.assertIn("6 GB cards can slow down.", known)
        rail = s26.split('id="versions-h"', 1)[1].split("</section>", 1)[0]
        self.assertIn('<time datetime="2026-11-28" title="November 28, 2026">Nov 28</time>', rail)

        s20 = self.page("en", "show20.html")
        self.assertIn("Gloves look mottled.", s20.split(current, 1)[1].split("</aside>", 1)[0])

        launcher = self.page("en", "launcher.html")
        self.assertNotIn(current, launcher)  # only the latest stable's notes count
        # Each card still shows its own known issues next to its notes.
        self.assertIn('<aside class="issues" aria-label="Known issues">', launcher.split('id="launcher-1.0.0"', 1)[1])

        s24 = self.page("en", "show24.html")
        self.assertNotIn("0.0.9", s24)  # not authored by the owner

    def test_start_page_links_launcher_zip(self):
        for lang in LANGS:
            text = self.page(lang, "start.html")
            self.assertIn("show-pc-1.1.0-win64-native-portable.zip", text)
            self.assertNotIn("/releases/download/", text)  # buttons go to the release page
            self.assertIn('class="btn" href="https://github.com/example/releases/tag/v1.1.0"', text)
            self.assertIn(self.tables[lang]("start_step4_title"), text)

    def test_online_page(self):
        for lang in LANGS:
            text = self.page(lang, "online.html")
            t = self.tables[lang]
            self.assertIn(f'<h1>{t("online_title")}</h1>', text)
            self.assertIn(f'<p class="lede">{t("online_intro")}</p>', text)
            steps = text.split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]
            self.assertEqual(steps.count('<li class="card">'), 5, lang)
            for i in range(1, 6):
                self.assertIn(f'<h2>{t(f"online_step{i}_title")}</h2>', steps, f"{lang} step {i}")
            self.assertIn(f'<p class="muted">{t("online_more_note")}</p>', text)

    def test_online_page_in_nav(self):
        for lang in LANGS:
            t = self.tables[lang]
            for name in PAGES:
                nav = self.page(lang, name).split('class="nav"', 1)[1].split("</nav>", 1)[0]
                self.assertIn('href="online.html"', nav, f"{lang}/{name}")
                self.assertIn(t("nav_online"), nav, f"{lang}/{name}")

    def test_online_page_content(self):
        text = self.page("en", "online.html")
        nav = text.split('class="nav"', 1)[1].split("</nav>", 1)[0]
        self.assertIn('href="online.html" aria-current="page"', nav)
        for phrase in ("MLB The Show 24", "Play online switch", "Online Rated and DD Casual",
                       "Ranked Seasons, Events and Battle Royale", "3 to 16 letters, digits, hyphens or underscores",
                       "Mods → Import faces", "Save logs for support",
                       "help channel for that game", "More games may get online play later.",
                       "same game files release", "Offline mode off"):
            self.assertIn(phrase, text, phrase)
        discord = json.loads(CONFIG.read_text(encoding="utf-8"))["DISCORD_INVITE_URL"]
        self.assertIn(f'href="{discord}"', text)
        self.assertNotIn("internet", text.lower())

    def test_deterministic(self):
        second = self.tmp / "again"
        self.assertEqual(run_build(second), 0)
        first_files = sorted(p.relative_to(self.out) for p in self.out.rglob("*") if p.is_file())
        second_files = sorted(p.relative_to(second) for p in second.rglob("*") if p.is_file())
        self.assertEqual(first_files, second_files)
        for rel in first_files:
            self.assertEqual((self.out / rel).read_bytes(), (second / rel).read_bytes(), str(rel))
        self.assertIn("December 1, 2026", self.page("en", "index.html"))  # from cache meta, not the clock

    def test_refuses_foreign_output_folder(self):
        foreign = self.tmp / "foreign"
        foreign.mkdir()
        (foreign / "keep.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(run_build(foreign), 1)
        self.assertTrue((foreign / "keep.txt").exists())


class DesignAssetTests(unittest.TestCase):
    def test_design_assets_used_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            design = tmp / "design"
            design.mkdir()
            (design / "banner-art.png").write_bytes(tiny_png(16, 4))
            (design / "header-banner.png").write_bytes(tiny_png(16, 4))
            (design / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            (design / "favicon-32.png").write_bytes(tiny_png(32, 32))
            (design / "apple-touch-icon.png").write_bytes(tiny_png(180, 180))
            (design / "og-image.png").write_bytes(tiny_png(12, 6))
            (design / "tokens.css").write_text(":root { --color-bg: #000; }\n", encoding="utf-8")
            out = tmp / "site"
            self.assertEqual(run_build(out, design=design), 0)
            css = (out / "style.css").read_text(encoding="utf-8")
            self.assertTrue(css.startswith('@import url("tokens.css");'))
            self.assertNotIn("fallback-tokens", css)
            self.assertTrue((out / "tokens.css").exists())
            self.assertTrue((out / "assets" / "banner-art.png").exists())
            self.assertFalse((out / "assets" / "header-banner.png").exists())  # README/Discord only
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('<section class="hero has-art">', index)
            self.assertIn('<img src="assets/favicon.svg" alt="" width="32" height="32">', index)
            self.assertIn('<link rel="icon" href="assets/favicon.svg" type="image/svg+xml">', index)
            self.assertIn('<link rel="icon" href="assets/favicon-32.png" type="image/png" sizes="32x32">', index)
            self.assertIn('<link rel="apple-touch-icon" href="assets/apple-touch-icon.png">', index)
            self.assertIn('<meta property="og:image:width" content="12">', index)
            self.assertIn('<meta name="theme-color" content="#0A1222">', index)
            es = (out / "es" / "index.html").read_text(encoding="utf-8")
            self.assertIn('<img src="../assets/favicon.svg"', es)
            self.assertIn('href="../style.css"', es)

    def test_css_only_header_without_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            self.assertEqual(run_build(out), 0)
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('<i class="brand-mark" aria-hidden="true"></i>', index)
            self.assertIn('<section class="hero">', index)
            self.assertNotIn("og:image", index)
            self.assertIn("fallback-tokens:start", (out / "style.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
