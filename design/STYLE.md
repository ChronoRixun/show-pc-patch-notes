# The Show PC — Patch Notes: style guide

**Concept: "night game scorebook."** A navy ground like a night sky over the field, chalk-white type,
and one warm accent taken from the red stitching of a ball. Motifs are generic and original: a
stitched seam, chalk foul lines and a diamond seen from above, scoreboard-style numerals. There are no
league, team, publisher or console marks anywhere, and game names appear only as plain text.

Everything here uses `tokens.css`. `src/site.css` is a working reference implementation of every
component below; the mockups were rendered from `src/timeline.html` and `src/game-23.html` with it.

## Files

| File | Size | Use |
| --- | --- | --- |
| `header-banner.png` | 1600×400 | Banner image with the site name, for READMEs and Discord posts |
| `header-banner-small.png` | 800×300 | Same, compact |
| `banner-art.png` | 1600×400 | Art only, no text: the background of the page hero, with the title in HTML |
| `og-image.png` | 1200×630 | Social preview (`og:image`, `twitter:image`) |
| `favicon.svg` | vector | Main favicon |
| `favicon-32.png` | 32×32 | Fallback favicon |
| `apple-touch-icon.png` | 180×180 | iOS home screen (full-bleed square; iOS rounds it) |
| `mockup-timeline-desktop.png` | 1440 wide | Timeline page, desktop |
| `mockup-timeline-phone.png` | 390 wide @2x | Timeline page, phone |
| `mockup-game-desktop.png` | 1440 wide | Per-game page (Show 23 as the example), desktop |
| `mockup-game-phone.png` | 390 wide @2x | Per-game page, phone |
| `mockup-components.png` | 1200 wide | Language menu open, filter bar, accents, badges, card in dark and light |
| `tokens.css` | | Custom properties, dark default + light theme |
| `src/` | | Mockup sources: `site.css`, page HTML, and the art pages used to render the PNGs |

The release text in the mockups is sample copy; versions and dates are placeholders.

```html
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="theme-color" content="#0A1222">
<meta property="og:title" content="The Show PC — Patch Notes">
<meta property="og:image" content="https://YOUR-SITE/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
```

## Colour

Dark is the default. Light applies with `<html data-theme="light">`, or automatically when the
system prefers light and no `data-theme` is set. `data-theme="light"` also works on any element to
scope a light panel. All text pairs below pass WCAG AA (4.5:1) in both themes.

| Token | Dark | Light | Role |
| --- | --- | --- | --- |
| `--color-bg` | `#0A1222` | `#F4F6FA` | Page ground |
| `--color-surface` | `#101B30` | `#FFFFFF` | Cards, panels, inputs |
| `--color-surface-2` | `#162440` | `#EDF1F7` | Active nav, pressed segments |
| `--color-surface-hover` | `#1B2B4C` | `#E4EAF3` | Hover rows |
| `--color-border` / `-strong` | `#22324F` / `#33466A` | `#D5DDEA` / `#B4C0D4` | Hairlines |
| `--color-text` | `#EAF0F8` | `#0E1A2E` | Body and headings |
| `--color-text-muted` | `#A3B1C8` | `#45536B` | Secondary text |
| `--color-text-faint` | `#8392AD` | `#5D6B83` | Meta, labels (never long text) |
| `--color-accent` | `#FF5A4E` | `#D23A30` | Stitch red: brand dash, rail stitches, current-language dot |
| `--color-link` / `-hover` | `#8FB8FF` / `#B9D2FF` | `#1F5FD1` / `#163F8C` | Links |
| `--color-focus` | `#FFC93C` | `#B87800` | Focus ring |
| `--color-warn`, `-bg`, `-border`, `-text` | yellow set | amber set | Known issues |

Use the accent sparingly: it marks the brand, not actions. Primary buttons are chalk on navy
(`--color-text` fill, `--color-bg` text).

### Per-source accents

| Source | Code tile | Token (dark / light) |
| --- | --- | --- |
| Launcher | `LN` | `--game-launcher` `#FF5A4E` / `#D23A30` |
| MLB The Show 20 | `20` | `--game-20` `#8BD45A` / `#347A0F` |
| MLB The Show 21 | `21` | `--game-21` `#79C9C9` / `#385C60` |
| MLB The Show 22 | `22` | `--game-22` `#F27075` / `#BF2227` |
| MLB The Show 23 | `23` | `--game-23` `#2FC6D6` / `#0A7684` |
| MLB The Show 24 | `24` | `--game-24` `#6E95FF` / `#2F5FD6` |
| International Classic | `IC` | `--game-24ic` `#FBC301` / `#805900` |
| MLB The Show 26 | `26` | `--game-26` `#B48CFF` / `#7444D0` |

Each has a `-tint` token for pressed chips. Text on a solid game colour uses `--game-ink`.
The launcher cards supply the teal, red and gold hues for Show 21, Show 22 and International Classic.
The accent sits next to the code tile and the plain-text name. In code, set `data-game="23"` on a wrapper and use `var(--g)` /
`var(--g-tint)` (see `site.css`).

## Type

System stacks only, no hosted font files. Every stack covers Latin, Cyrillic and Hangul.

- `--font-display`: Bahnschrift (Windows) → DIN Alternate (Apple) → Roboto Condensed → system.
  Headings, version numbers, dates, code tiles. Bahnschrift has Cyrillic; Hangul falls back to
  Malgun Gothic / Apple SD Gothic Neo / Noto Sans KR.
- `--font-body`: system-ui stack with explicit Hangul fallbacks.
- `--font-mono`: ui-monospace stack, for language codes and copyable paths.
- `:root:lang(ko)` switches headings to the body stack and removes label tracking. Use
  `word-break: keep-all` for Korean (in `site.css`).

| Token | rem / px | Use |
| --- | --- | --- |
| `--text-xs` | 0.75 / 12 | Badges, uppercase labels |
| `--text-sm` | 0.875 / 14 | Meta, nav, chips, callout body |
| `--text-base` | 1 / 16 | Body, release notes |
| `--text-md` | 1.125 / 18 | Card title on phone, hero lede |
| `--text-lg` | 1.375 / 22 | Card title |
| `--text-xl` | 1.75 / 28 | Month heading |
| `--text-2xl` | 2.25 / 36 | Page title on phone |
| `--text-3xl` | 3 / 48 | Page title |
| `--text-4xl` | 4.5 / 72 | Large numerals |

Version numbers: display font, bold, `font-variant-numeric: tabular-nums`, 26 px desktop / 22 px
phone. Uppercase labels use `--tracking-label` (0.08em). Body line height `--leading-body` (1.6).

## Spacing, radius, layout

- Spacing on a 4 px base: `--space-1` (4) to `--space-16` (64). Card padding 20/24, phone 16.
- Radius: `--radius-xs` 3 (code tiles), `-sm` 6 (buttons, inputs), `-md` 10 (callouts),
  `-lg` 14 (cards, panels), `-pill` (chips, badges).
- `--content-max` 1120 px, side padding 32 px (16 px on phone). Phone breakpoint: 720 px.
- Touch targets at least `--touch-min` (44 px) on anything tappable on phone.

## Components

### Site header and language selector

- Sticky bar, `--header-height` 64 (56 on phone), translucent `--color-bg` with a hairline below.
- Left: favicon mark + **The Show PC** (display, bold) + "— Patch Notes" (muted, red dash).
  The site name stays exactly "The Show PC — Patch Notes" in every language.
- Middle: section links (All releases, Launcher, Show 20, 23, 24, 26); current one gets
  `aria-current="page"` and `--color-surface-2`.
- **Top-right: language selector**, then the theme toggle. The button shows a globe icon, the
  current language's native name ("English") and a chevron. The menu (`--lang-menu-width` 220 px,
  `--z-menu`) lists each language in its own name and script, with its code at the right in mono:
  English EN, Español ES, Français FR, Русский RU, 한국어 KO. Current item: `aria-current="true"`,
  surface-2 fill and a red dot. Each link carries `lang` and `hreflang`.
- **Phone:** "Patch Notes" and the section links hide; the language button collapses to globe +
  `EN` + chevron; a menu button (hamburger) holds the section links. The language menu opens as a
  full-width sheet under the header (8 px inset), rows 44 px tall.
- The header is a separate bar above the hero, so the art never sits under the language button.

### Hero band

`banner-art.png` as background (`right center / auto 100%`), with the title as live HTML:
"The Show PC" (64 px display bold) + "— Patch Notes" (0.62 em, red dash), a one-line lede, and the
five-colour key line. On phone the title is 44 px with "— Patch Notes" on its own line, and the art
shifts to `72% center`. Per-game pages skip the art and use the big outline numeral instead.

### Filter bar

Sticky under the header. Left: chips in one scrollable row: **All**, then one per source (code tile +
"Launcher" / "Show 20" …). Pressed chip: `aria-pressed="true"`, border in the game colour and
background in its tint (All uses chalk border). Right: a segmented control **All · Stable · Beta**.
On phone the chips show code tiles only and the segmented control drops to a second row.

### Release card

```
[23] MLB The Show 23                          (STABLE)
0.2.17  Season mode and roster updates
Nov 28, 2026 · Windows 10/11 · 64-bit
NEW
 • …
FIXED
 • …
[ Known issues callout, if any ]
─────────────────────────────────
[ Download ]   Release page →
```

- Surface fill, 1 px border, `--radius-lg`, `--shadow-card`. No coloured side stripe: the game
  shows through the code tile, the bullet markers and the timeline dot.
- Version and title share one baseline row. Section labels (New, Changed, Fixed) are uppercase
  `--text-xs` faint.
- On per-game pages the tile and game name are replaced by the date.
- **Channel badge:** Stable = solid chalk pill (`--channel-stable-*`). Beta = transparent pill with
  a 1.5 px dashed border and a small diamond before the word (`--channel-beta-*`). Shape tells them
  apart, so neither clashes with a game colour.

### Timeline (combined page)

Month headings ("December 2026" + release count). Each entry: date column (day in large display
numerals, month in small caps), a rail with a dot in the game colour, then the card. The rail is a
thin chalk line with faint red stitch ticks (the ball's seam). On phone the rail and date column
hide and the date moves into the card meta.

### Known issues callout

Inside a card under the notes, and as "Current known issues" at the top of a game page's sidebar
(above the release list on phone). `--color-warn-bg` fill, 1 px `--color-warn-border`,
`--radius-md`, a warning-triangle icon + bold "Known issues" in `--color-warn`, items in
`--color-warn-text`. Mark it up as `<aside aria-label="Known issues">`.

### Per-game page

Breadcrumb, then a hero with the game's number as a large outline numeral (stroke and underline in
the game colour), the plain-text game name, a one-line lede and three stat tiles (Latest stable,
Latest beta, Releases). Body: release cards on the left; sidebar with current known issues, a
version index (version, date, small badge) and links to the other sources.

## Accessibility and text

- Focus ring: 2 px `--color-focus`, offset 2 px, on every interactive element.
- Icon-only buttons carry `aria-label` ("Switch to light theme", "Menu", "Language: English").
- Keep text out of images: the only text in any image is the site name. All other copy is HTML so it
  can be translated.
- Release-note language: short lines, one change per bullet, plain words.
- Footer disclaimer (in the mockups): free fan-made community project, not affiliated with or
  endorsed by any league, players association or game publisher; play only copies you own.

## Don't

- No league, players association, publisher, studio, console or team marks, wordmarks, uniforms,
  game art or screenshots, and no look-alikes of them.
- No new accent colours beyond the source accents above, the stitch red and the warning yellow.
- Don't put the language selector or other controls on top of the banner art.
