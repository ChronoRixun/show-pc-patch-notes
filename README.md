# The Show PC patch notes

A static website with the release notes of The Show PC: the Windows launcher and
the PC ports of four PlayStation baseball games. The pages are built from the
public GitHub releases of the project's repositories. The site is plain HTML,
one stylesheet and one small optional script. It uses no external fonts, CDNs
or trackers.

Fan-made project. Not affiliated with or endorsed by MLB, the MLBPA, Sony
Interactive Entertainment or San Diego Studio. No game files are hosted here.

## Build locally

You need Python 3.11 or newer. The build uses only the standard library.

```
py -3.11 tools/build.py              # fetch releases, save ./cache/, write ./site/
py -3.11 tools/build.py --offline    # write ./site/ from ./cache/ without fetching
py -3.11 tools/build.py --out DIR    # write the site to DIR
```

Other flags: `--cache DIR`, `--config FILE`, `--design DIR`, `--i18n DIR`, `--quiet`.

The build reads a GitHub token from `GITHUB_TOKEN` or `GH_TOKEN`, or else from
`gh auth token`. The token only raises the API rate limit. Without one the build
still works for public repositories.

The build deletes and rewrites the output folder only if an earlier build made
it (it leaves a `.patch-notes-build` marker). It will not write into another
non-empty folder.

Open `site/index.html` in a browser to look at the result. `./cache/` and
`./site/` are not committed.

Run the tests:

```
py -3.11 -m unittest discover -s tools -p "test_*.py" -v
```

The tests build the site from the small fixture in `tools/fixtures/cache/`.

## How releases flow in

`site.json` lists the sources. For each one the build calls
`GET /repos/{owner}/{repo}/releases` with
`Accept: application/vnd.github.html+json` and uses GitHub's rendered
`body_html`, so no Markdown library is needed.

| Source | Repository | Tags |
| --- | --- | --- |
| Launcher | `ChronoRixun/show-pc-launcher` | `v*` |
| Show 20 | `ChronoRixun/show20-pc` | `set-v*` |
| Show 23 | `ChronoRixun/show23-pc` | `set-v*` |
| Show 24 | `ChronoRixun/show24-pc` | `set-v*` |
| Show 26 | `ChronoRixun/show26-pc` | `v*` |
| Earlier Show 23 launcher (archive) | `ChronoRixun/show23-pc-launcher` | `v*` |

Rules:

- Only published releases whose author is `OWNER` (`ChronoRixun`) and whose tag
  matches the source's `tag_pattern` are shown. Drafts, releases by other
  authors (for example in a fork) and other tag styles are skipped, and the
  build prints each skip.
- A GitHub pre-release is shown as **Beta**, everything else as **Stable**.
- Order is newest first by publish time. Equal times fall back to the order of
  `site.json`, then the version.
- "Latest stable" is the newest non-pre-release. "Latest beta" appears only when
  the newest pre-release has a higher version than the latest stable.
- Each card shows the opening paragraph and the first change section ("What's
  new", "New in …", "What's fixed", "Fixed in …"). The other sections sit under
  "Read more". A heading is an `<h1>`–`<h4>`, or, in notes without headings, a
  paragraph that is only bold text, such as **Known issues**.
- A section whose heading starts with "Known" ("Known issues", "Known limits",
  "Known limitations") is shown as a Known issues box. On a game page, the box
  at the top comes from the latest stable release only. If it has none, there
  is no box.
- The release HTML is cleaned before use. Only `p ul ol li strong em code pre a
  h1-h4 table thead tbody tr th td br hr blockquote` survive, and links keep
  only an `http`/`https` `href`. Scripts, styles, frames, forms, SVG and images
  are removed with their contents; other tags are removed but their text is
  kept; all other attributes are dropped.
- The archive source (`archive_for` in `site.json`) appears only at the bottom
  of the Show 23 page, under "Older releases", and not in the combined
  timeline.

To add a game, add a source to `site.json` (with `page`, `tile` and `color`),
add a colour for it to `design/tokens.css` and the `[data-game]` rules in
`tools/static/style.css`, and rebuild.

## Pages and languages

Every page exists in English (the site root) and in `es/`, `fr/`, `ru/`, `ko/`
and `pt/` (Brazilian Portuguese):

- `index.html`: all releases, newest first, grouped by month, with a filter bar.
  The game chips are links to the game pages, so they work without JavaScript.
  The Stable/Beta switch needs JavaScript and is hidden without it.
- `launcher.html`, `show20.html`, `show23.html`, `show24.html`, `show26.html`:
  latest stable and beta, current known issues, a version list and the full
  history.
- `start.html`: how to get started.

Site labels live in `i18n/<lang>.json`. `en.json` is the source, and every
language file must have exactly the same keys and placeholders; the build stops
on a missing key. Each language after the first uses translated release notes
when available. Each untranslated release shows a short notice and the English
notes on its card.

The language list in the header is a set of plain links to the same page in
each language. `site.js` remembers a manual choice. On the very first visit to
the English home page only, it picks a language from the browser settings, and
never redirects again after that. Browser preferences such as `pt`, `pt-BR`
and `pt-PT` all select `pt/`.

## Adding a translation

1. With a populated cache, run `py -3.11 tools/build.py --check-translations`.
   It lists missing translations by repository and tag, including the archive,
   without fetching releases or writing the site. The default is Spanish.
   Pass `--language fr`, `--language ru`, `--language ko` or `--language pt` to check another language.
2. Copy the release's decoded `body_html` from `cache/<owner>__<repo>.json`
   into `translations/<lang>/<owner>__<repo>/<tag>.html`, for example
   `translations/es/ChronoRixun__show24-pc/set-v0.1.5.html`.
   Save the HTML fragment as UTF-8 with LF line endings. The build applies the
   same HTML cleanup as for English.
3. Translate the prose and headings. Use these headings for previews and known issues.

   | Language | Changes | Known issues |
   | --- | --- | --- |
   | es | Novedades, Correcciones | Problemas conocidos, Limitaciones conocidas |
   | fr | Nouveautés, Corrections | Problèmes connus, Limites connues |
   | ru | Что нового, Исправления | Известные проблемы, Известные ограничения |
   | ko | 새로운 기능, 수정 사항 | 알려진 문제, 알려진 제한 사항 |
   | pt | Novidades, Correções | Problemas conhecidos, Limitações conhecidas |

   Keep the markup, links, code, filenames, versions and SHA-256 tables intact.
   Use the launcher's labels in the target language and keep game, mode and
   overlay names in English. For Portuguese, use the English launcher labels
   with a short explanation in Portuguese where helpful.
4. Run the check again and build with `py -3.11 tools/build.py --offline`.
   Review the card and known issues on the translated game page. To try another
   translation folder, pass `--translations DIR` to either command.

## Design assets

The build uses these files from `design/` when they exist and falls back to CSS
when they don't:

| File | Use |
| --- | --- |
| `tokens.css` | Copied to the site and imported by `style.css` (colours, type, spacing) |
| `banner-art.png` | Background of the home page hero; the title is HTML text |
| `favicon.svg`, `favicon-32.png`, `apple-touch-icon.png` | Icons; `favicon.svg` is also the mark next to the site name |
| `og-image.png` | Social preview (`og:image`) |

`header-banner.png` and `header-banner-small.png` are for READMEs and Discord
posts, not the site. `design/STYLE.md` describes the design, and `design/src/`
holds the sources of the art and the reference CSS.

## Configuration (`site.json`)

- `SITE_URL`: the public address, used for canonical, `hreflang` and `og:` URLs.
  Change it if the site is published somewhere else.
- `DISCORD_INVITE_URL`: the community Discord invite used in the footer and on
  the Start here page. Fill in the real invite.
- `OWNER`: the only release author whose releases are shown.
- `languages`: the first one is the default and lives at the site root.
- `sources`: see above.

## Publishing with GitHub Pages

`.github/workflows/pages.yml` builds the site every 6 hours, when started by
hand (`workflow_dispatch`) and on a `repository_dispatch` event. It runs the
tests, builds with the workflow's read-only `GITHUB_TOKEN`, and uploads the
`site/` folder.

Nothing is deployed until you:

1. turn on GitHub Pages for the repository with **GitHub Actions** as the
   source, and
2. add the repository variable `PAGES_ENABLED` with the value `true`.

To rebuild right after a release, a release repository can send a
`repository_dispatch` event to this repository. That needs a token with access
to this repository, stored as a secret in the release repository, for example:

```
gh api repos/ChronoRixun/show-pc-patch-notes/dispatches -f event_type=release-published
```

Without it, new releases appear at the next scheduled build.
