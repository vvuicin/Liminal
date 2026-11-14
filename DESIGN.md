# DESIGN.md — TET·VISION design language

The visual and interaction language of the NASA TET·VISION dashboard, as built. It describes the current code, not a target state. Gaps between this and the design-system quality bar are listed under [Known gaps](#14-known-gaps-and-token-debt), not hidden.

- **Platform:** desktop web only. Fixed dense grids, no breakpoints. React 18 via browser Babel; inline styles + `styles/hud.css`.
- **Source of truth:** `styles/hud.css` `:root` and the `Hud*` primitives in `components/hud.jsx`. There is **no Figma file or Figma variable collection** yet, so code is the only source.
- **Reference:** GMunk's HUD work for *Oblivion* (2013). Stills in `docs/reference/`.

---

## 1. Principles

1. **Instrument, not website.** Every surface reads as a calibrated readout: thin lines, tick marks, coordinates, IDs, timestamps. Avoid decoration that doesn't look measured.
2. **Black field, cream ink, one hot colour.** Warm near-black base, warm near-white for primary information, steel for secondary. Amber/orange (`accent`) is reserved for live, hazardous, selected, or actionable items. Teal (`cool`) marks secondary telemetry.
3. **Hairlines over fills.** Structure comes from 1px lines at low opacity, not shaded cards. No border radius anywhere. No drop shadows, except on floating layers.
4. **Data first, then explanation.** Terse uppercase labels sit on the surface. Plain-English explanations live one step away: tooltip (`Tip`) on hover, full context in the right drawer.
5. **Ambient, restrained motion.** Slow rotations, scan sweeps, blinking cursors and rolling counters make the screen feel live. Nothing bounces or eases playfully. Everything still makes sense with motion off.
6. **Square geometry.** Markers, dots, status lights and plot points are squares (`rect`), not circles. Circles appear only as rings, orbits and radar.

---

## 2. Colour

### 2.1 Tokens (`styles/hud.css :root`)

| Token | Value | Role | Contrast on `#0a0a0a` |
|---|---|---|---|
| `--hud-bg` | `#0a0a0a` | App background, drawer, text on solid accent | — |
| `--hud-bg-deep` | `#050505` | Frame vignette edge, `body` | — |
| `--hud-panel` | `rgba(18,18,20,0.65)` | Translucent panel fill (defined, rarely used) | — |
| `--hud-ink` | `#f5f1e8` | Primary values, titles, bracket strokes | 17.6 : 1 |
| `--hud-ink-dim` | `#c9c4b8` | Body copy, secondary values, inactive tabs | 11.4 : 1 |
| `--hud-steel` | `#8a9199` | Labels, units, metadata, axis text | 6.2 : 1 |
| `--hud-steel-dim` | `#4a5058` | Unlit bar segments, low-intensity bars, dotted rules | 2.4 : 1 (non-text only) |
| `--hud-accent` | `#e87a2a` in CSS, **overridden at runtime** (see 2.3) | Live / hazard / active / hover / selected | 6.8 : 1 (`#e87a2a`), 6.0 : 1 (`#ff4d1f`) |
| `--hud-accent-2` | `#d84a1a` | Alert. **Defined but unused.** | 4.6 : 1 |
| `--hud-cool` | `#6ba0b8` | Telemetry, mid-intensity, secondary measures | 6.9 : 1 |
| `--hud-grid` | `rgba(200,195,180,0.06)` | Background grid lines | — |
| `--hud-grid-2` | `rgba(200,195,180,0.12)` | Dot grid | — |
| `--hud-hairline` | `rgba(245,241,232,0.22)` | Default panel border, dividers, axes | — |
| `--hud-hairline-soft` | `rgba(245,241,232,0.08)` | Row separators, chart gridlines, tab dividers | — |

### 2.2 Semantic usage

| Meaning | Colour | Examples |
|---|---|---|
| Primary reading | `ink` | Big values, drawer titles, panel titles |
| Supporting reading | `ink-dim` | Body copy, tooltip text, inactive tab labels |
| Label / metadata | `steel` | `HudLabel` default, units, timestamps, IDs |
| Live / hot / hazard | `accent` | `LIVE` chip, PHA asteroids, ISS lat/lon, intensity > 0.6 |
| Interactive affordance | `accent` | Hover outline, active tab, selected marker, `▸ MORE` |
| Telemetry / moderate | `cool` | Altitude, velocity, temperatures, `SYNC` chip, intensity 0.35–0.6 |
| Inactive / off | `steel-dim` | Unlit `HudBar` segments, intensity < 0.35 |

**Intensity ramp** (DONKI events and similar): `> 0.6` → accent, `> 0.35` → cool, else steel-dim. Overview Datalinks uses 0.7 / 0.4. Use the 0.6 / 0.35 pair for new work.

### 2.3 Accent is themable

The Tweaks panel sets `--hud-accent` on `<html>` at runtime. `TWEAK_DEFAULTS.accent` is `#ff4d1f`, so **the shipped accent is `#ff4d1f`, not the CSS value `#e87a2a`**. Swatches: `#ff4d1f`, `#e87a2a`, `#ffc247`, `#4fd4ff`, `#7bff8a`.

Consequence: any literal `rgba(232,122,42,…)` (the old accent as a tint) does **not** follow the Tweak. Tints currently hardcoded this way:

- `0.06`: `DrawerNote` background
- `0.08`, `0.10`, `0.12`, `0.18`: hover fill (`.hud-clickable`), active tab, next-approach row, NEO tab tints
- `0.10`: `.hud-chip--hot` background

New work should derive tints from the token (for example `color-mix(in srgb, var(--hud-accent) 12%, transparent)`) rather than add literals.

### 2.4 Recurring literal colours (untokenised)

| Literal | Used for | Suggested token |
|---|---|---|
| `#1a1a1a` | Section header strip on list panels (Crew Roster, NEO table, Map legend) | `--hud-bg-strip` |
| `rgba(10,10,10,0.7–0.96)` | Floating overlays: tooltips, info cards, reticle readout, globe Reset | `--hud-overlay` (one value, ~0.92) |
| `rgba(0,0,0,0.5)` | Drawer scrim | `--hud-scrim` |
| `#000` | Media wells behind imagery/globe | `--hud-bg-media` |
| `#2a1a3a → #0a0a1a → #000`, `#ffd78a`, `#fff6d5` | Procedural starfield fallback | Leave as illustration, not UI tokens |
| `0x1a3a5a` | Globe photo-mode fallback surface | Leave in Three.js |

These suggested names are proposals. Don't add them in code until they exist in Figma (see §15).

---

## 3. Typography

### 3.1 Families (`--font-*`)

| Token | Family | Role |
|---|---|---|
| `--font-display` | Barlow Condensed (→ Rajdhani) | Labels, values, titles, buttons, chips. Thin and condensed. |
| `--font-sans` | Rajdhani | Body copy: tooltips, drawer notes, descriptions. Base `.hud` font. |
| `--font-mono` | JetBrains Mono | Telemetry readouts, IDs, coordinates, table cells, logs, axis ticks |

All loaded from Google Fonts in `hud.css`. `.hud` enables `tnum` + `ss01` globally; every numeric primitive also sets `font-variant-numeric: tabular-nums`. **Numbers must never reflow as they tick.**

### 3.2 Text roles

| Role | Primitive | Family / weight | Size (px) | Tracking | Case |
|---|---|---|---|---|---|
| Micro label | `HudLabel size={7–8}` | display 400 | 7–8 | 0.24em (0.3em for `--tiny`) | UPPER |
| Label (default) | `HudLabel` | display 400 | 9–10 | 0.24em | UPPER |
| Panel / tab title | `HudLabel size={11}` | display 400 | 11 | 0.25em | UPPER |
| Masthead | `HudLabel size={14} track={0.4}` | display 400 | 14 | 0.4em | UPPER |
| Readout | `HudMono` | mono 300 | 8–11 | 0.02em | as data |
| Value S / M / L | `HudValue` | display 300 | 13–16 / 18–22 / 24–34 | 0.02em | as data |
| Drawer title | `DrawerTitle` | display 300 | 24 | 0.06em | UPPER |
| Drawer kicker | `DrawerTitle` | display 400 | 10, accent | 0.3em | UPPER |
| Drawer row value | `DrawerRow` | mono | 13 | — | as data |
| Body | inline / `DrawerNote` | sans | 11 (tooltip, cards) / 13 (drawer) | default | Sentence |

Line height: values `1`; body `1.45–1.55`; feed log `1.6`.

**Observed size scale:** 7 · 8 · 9 · 10 · 11 · 13 · 14 · 16 · 18 · 20 · 22 · 24 · 26 · 28 · 34. Over 70% of text is 8–9px. That density is part of the look, but 7–8px fails practical legibility and is a known accessibility issue (§13).

### 3.3 Copy conventions

- Labels are **UPPERCASE, abbreviated, joined with a middle dot `·`**: `EARTH·OBS`, `ALT·KM`, `MISS·LD`, `NASA · DEEP SPACE NETWORK`.
- Units ride with the value in mono, often at `opacity: 0.6`: `12.4 LD`, `27,580.2 km/h`.
- Glyph vocabulary: `▸` call to action / active, `●` recording, `▊` text cursor, `◉` tracked object, `▲▼` sort, `×` close.
- IDs and codes look machine-generated: `PKT·0x3F2A`, `SESSION 6A1F…`, tab IDs `01`–`06`.
- Explanations are plain English, sentence case, and defined once in `GLOSSARY` (`components/extras.jsx`).

---

## 4. Spacing and sizing

No spacing tokens exist. Values are inline numbers.

| Observed (px) | Frequency | On 4pt grid? | Nearest 4pt |
|---|---|---|---|
| 1, 2, 3 | Micro gaps (bar segments, list rows) | No | Treat as hairline/optical, keep |
| 4 | Common | Yes | `space1` |
| 6 | Common (row gaps, small padding) | **No** | 4 or 8 |
| 8 | Common | Yes | `space2` |
| 10 | Most common gap + panel padding | **No** | 8 or 12 |
| 12 | Most common padding (tab body, header) | Yes | `space3` |
| 14 | Shell padding, tab button padding | **No** | 12 or 16 |
| 16, 20, 24 | Header gaps, drawer padding | Yes | `space4`, `space5`, `space6` |

`.hud-gap-1/2/3/4/6` in `hud.css` (4/8/12/16/24) are already a correct 4pt scale but barely used.

**Rule for new work:** use 4 / 8 / 12 / 16 / 24 only. Values of 1–3px are allowed only for hairline-level optical gaps such as bar segments. Snapping existing 6/10/14 values is a separate migration (§14).

### Fixed dimensions worth keeping

| Element | Size |
|---|---|
| Bracket corner | 8px (`HudCorner`) / 10px (`.hud-bracket-4`) / 18px on hero media |
| Status square / list bullet | 6 × 6 |
| `InfoDot` | 12 × 12 |
| Drawer width | 420 |
| Tooltip width | 220 (240–380 for globe info) |
| Reticle | 80 |
| Radar / scatter | 420 |

---

## 5. Layout

### 5.1 App shell (`Chrome`, `components/chrome.jsx`)

```
┌───────────────────────────────────────────────────────────── padding 14 ─┐
│ HEADER   60px   grid 280 | 1fr | 280   logo+ONLINE · masthead+LIVE · UTC │
├──────────────────────────────────────────────────────────────────────────┤
│ TABS     30px   six equal buttons, 01–06                                 │
├──────────────────────────────────────────────────────────────────────────┤
│ BODY     1fr    active tab, overflow hidden                              │
├──────────────────────────────────────────────────────────────────────────┤
│ STATUS   28px   PKT · CRC · RX  ……  NEOS · ALERTS · level meter · PWR    │
└──────────────────────────────────────────────────────────────────────────┘
```

Full viewport (`100vw × 100vh`), `overflow: hidden` on `body`. The page never scrolls; only inner lists do.

### 5.2 Tab body grids (outer padding 12, gap 12)

| Tab | Columns |
|---|---|
| Overview | `260px · 1fr · 260px`: left telemetry rail, hero image, right feeds rail |
| Earth | `1.6fr · 1fr`: globe well, legend + data |
| NEO | radar/scatter well and sortable table + detail |
| Space Weather | `1fr · 1.2fr` |
| Deep Space | `1.2fr · 1fr` |
| Mars | `1fr · 1.2fr`, with `repeat(4, 1fr)` stat strips |

Patterns:
- **Hero well + rails:** one dominant visual (image, globe, radar) with dense rails of small instrument panels.
- **Stat strip:** `repeat(4, 1fr)` row of label + `HudValue` pairs under a hero.
- **Data table:** fixed-width numeric columns, flexible name column, for example NEO `32px 1fr 78px 56px 60px 70px 32px`, gap 10.
- Rails stack panels with `gap: 10`. The last panel takes `flex: 1` to fill the height.

---

## 6. Surfaces and structure

No radius, ever. Depth comes from line weight and overlay opacity, not elevation.

| Surface | Recipe | Use |
|---|---|---|
| **Hairline panel** | `border: 1px solid var(--hud-hairline)`, padding 10 | Default container |
| **Instrument group** | `.hud-bracket-4` (four 10px L-corners in `ink`), padding 10, no border | Hero-level telemetry groups (ISS block, key readouts). Use sparingly. |
| **List panel** | Hairline panel + header strip `#1a1a1a`, padding `4px 8–10px`, label left, count/hint right | Crew roster, NEO table, map legend |
| **Priority list panel** | Header strip filled `var(--hud-accent)`, text `var(--hud-bg)` | One per screen at most (NEO · PRIORITY) |
| **Media well** | Hairline border, `#000` background, `overflow: hidden`, radial vignette `transparent 35% → rgba(0,0,0,0.7)` | Imagery, globe, hero |
| **Floating card** | `rgba(10,10,10,0.78–0.94)`, 1px hairline or accent border, padding `8–14px` | Info card over imagery, tooltips, readouts |
| **Drawer** | Fixed right, 420 wide, `#0a0a0a`, `border-left: 1px solid accent`, padding 24, shadow `-10px 0 40px rgba(0,0,0,0.6)`, scrim `rgba(0,0,0,0.5)` | All detail views |
| **Frame** | `.hud-frame`: radial `#0e0e0f → bg-deep` + SVG film grain overlay (opacity via Tweaks) | Root only |

Dividers: `HudDivider` / `.hud-hair-*` (hairline). Row separators use `hairline-soft`. Data-row leaders are `1px dotted hairline-soft`.

---

## 7. Signature motifs

Use these for identity. Each should mean something where it appears.

| Motif | Implementation | Meaning |
|---|---|---|
| Four-corner brackets | `.hud-bracket-4`, `<HudCorner>`, 18px corners on hero | "Instrumented / targeted region" |
| Coordinate grid | 14 × 8 hairline SVG grid over hero with `A–H` / `1–13` mono labels | Spatial addressing; reticle reports `ROW·COL` |
| Reticle | `<HudReticle>` in accent, with `LOCK · C·7` readout | Current focus target; clickable |
| Tick strips | `.hud-ticks`, `.hud-ticks-lg`, `<HudTicks>` (every 5th emphasised) | Scale / ruler |
| Rings | `<HudRing>` (ticks every 5th longer, accent fill arc), spinning distance rings | Phase, orbit, range |
| Segmented bars | `<HudBar>` (lit = ink/accent, unlit = steel-dim, gap 2) | Level, fuel, capacity |
| Intensity columns | Flex bars, height = intensity, coloured by ramp (§2.2) | Event history |
| Level meter | 12 × (3 × 12) bars animating in status bar | Link activity |
| Scan line | `ScanField`: 2px accent vertical scan (7s) + 1px ink horizontal sweep (11s) | "Live surface" on hero media |
| Square markers | 6×6 status squares; plot points `rect` 4–16px, selected = 1.5px accent stroke | Objects / status |
| Leader rows | `HudDataRow`: label · dotted leader · mono value | Spec sheets |

---

## 8. Component inventory

### 8.1 Primitives (`components/hud.jsx`, all on `window`)

| Component | Key props | Live usage |
|---|---|---|
| `HudLabel` | `tone: steel·ink·hot·cool·primary`, `size=10`, `track=0.24` | Everywhere |
| `HudValue` | `tone: ink·hot·cool·steel`, `size=32`, `weight=300` | Everywhere |
| `HudMono` | `tone: ink-dim·ink·hot·cool·steel`, `size=10` | Everywhere |
| `HudChip` | `tone`, `solid` | Status (`LIVE`/`SYNC`, `STORM`/`QUIET`) |
| `HudRing` | `size, innerRadius, rings, ticks, spin, fillPct` | Orbital phase |
| `HudReticle` | `size, color` | Hero target |
| `HudRadar` | `points[{angle,r,size,hot,selected,label,onClick,trailFrom}]`, `rings, sectors, spin, ringLabels, customRings` | NEO polar view |
| `HudScatter` | `points[{x,y,…}]`, `xRange, yRange, xTicks, yTicks, xLabel, yLabel` | NEO energy-vs-miss |
| `HudBar` | `value 0–1, segments, color, dim, height` | Mars |
| `HudClock`, `HudMissionDay` | — | Header |
| `HudCorner`, `HudTicks`, `HudDataRow`, `HudHeader`, `HudSparkline`, `HudBars`, `HudDivider`, `HudScanline` | — | **Defined, not used in live tabs.** Prefer these before writing new inline equivalents. |

**Tone vocabulary is shared** across `HudLabel`, `HudValue`, `HudMono`, `HudChip`: `ink`, `steel`, `hot` (accent), `cool`. Keep new components on the same prop name and values. `hot` is the code name for accent.

### 8.2 Interaction and overlay (`components/extras.jsx`)

| Component | Role |
|---|---|
| `Tip` | Hover tooltip. Overlay card, 1px accent border, 5px accent caret, sans 11px, 220 wide. `placement: top·bottom`. |
| `InfoDot` | 12px square `?` in steel that wraps `Tip`. Used in drawer rows. |
| `DrawerProvider` / `useDrawer().open(node)` | Single global right drawer |
| `DrawerTitle` | `kicker` (accent) · `title` · `sub` (mono steel) |
| `DrawerRow` | 140px label column + mono value, `tone`, optional `info` → `InfoDot` |
| `DrawerNote` | Accent-tinted box, sans 13 / 1.5: the plain-English paragraph |
| `*Detail` (ISS, APOD, NEO, Crew, SpaceWx, Donki, Exoplanet, Mars, Earth, RoverPhoto, DeepSky) | Drawer bodies: title → rows → note → optional external link `▸ …` |
| `APODImage`, `DeepSkyImage` | URL cascade, then procedural starfield fallback |

### 8.3 Composite (`chrome.jsx`, `tabs.jsx`, `globe.jsx`)

`Chrome`, `StatusBar`, `Ticker` (eases to target in 8 steps of 40ms), `ScanField`, `FeedStream` (rolling 6-line log, older lines fade to 0.3), `MapLegendPanel`, `GlobeWithReadout`, `Globe3D` (contour shader in `ink` or photo texture).

### 8.4 Controls

There is no shared Button primitive. Three inline recipes exist:

| Control | Rest | Active / selected | Hover |
|---|---|---|---|
| Tab | transparent, `ink-dim`, label 11 / 0.25em | accent tint bg, accent text, 2px accent left bar, blinking `▸` | background transition 0.2s (no distinct hover colour) |
| Segmented toggle (Contour / Photo) | transparent, `ink-dim`, hairline outer border + dividers, display 10 / 0.24em, padding `6px 14px` | solid accent fill, `bg` text | none |
| Ghost button (Reset, Close, Tweaks toggle) | `rgba(10,10,10,0.85)` or transparent, hairline border, `ink-dim` | — | accent text + accent border |

---

## 9. Interaction states

| State | Treatment | Status |
|---|---|---|
| Hover (clickable card/row) | `.hud-clickable`: accent tint 12% + inset 1px accent ring, 0.15s | ✅ Consistent |
| Hover (data term) | `Tip` tooltip | ✅ |
| Hover (reticle) | scale 1.06 + target card fades/slides in 3px, 0.18s | ✅ |
| Affordance hint | `▸ MORE` / `▸ CLICK FOR FULL DETAIL` in accent, often blinking | ✅ |
| Active / selected | Accent text or fill; plot points get 1.5px accent stroke; table row scrolls into view | ✅ |
| Sortable header | Dotted steel-dim underline → accent on hover; `▲▼` on active key | ✅ |
| Loading | Header chip `LIVE` (solid accent) → `SYNC` (cool outline); counts show `…`; baked data renders immediately | ✅ (no skeletons by design) |
| Error / offline | Silent fallback to baked data, starfield, or blue globe | ⚠️ Not surfaced to the user |
| Empty | — | ❌ Not designed |
| Focus-visible | Browser default only, on the few real `<button>`s | ❌ Missing |
| Pressed | — | ❌ Missing |
| Disabled | — | ❌ Missing |

---

## 10. Motion

The motion spec is what's in code. Durations are intentionally long and linear for ambient loops and short ease-out for UI responses.

### Ambient loops

| Name | Duration | Easing | Where |
|---|---|---|---|
| `hud-rot` | 24s (header glyph), 30s (hero rings), 40s (`.hud-rot`), 80s (orbital ring) | linear | Rings, radar sectors |
| `hud-rot-rev` | 60s | linear | Counter-rotating rings |
| `hud-scan-v` | 7s | linear | Hero vertical scan, 2px accent |
| `hud-sweep-h` | 11s | linear | Hero horizontal sweep, 1px ink at 0.3 |
| `hud-scan` | 6s | linear | `.hud-scan` / `HudScanline` |
| `hud-blink` | 1.6s | ease-in-out | `● REC` |
| `hud-blink-fast` (`.hud-cursor`) | 1s | steps(2) | Clock colons, `▸`, `▊` |
| `hud-readout` (`.hud-pulse`) | 2.4s | ease-in-out | Defined, unused |
| JS tickers | 900ms–1.4s intervals | — | ONLINE light, ISS ticker, status meter, feed log |

### UI responses

| Interaction | Duration | Easing |
|---|---|---|
| Hover tint / border | 0.15s | default |
| Tab background | 0.2s | default |
| Reticle hover, target card | 0.18s | ease |
| Reset button reveal | 0.25s | opacity |
| Drawer in | 0.22s slide from right | ease-out |
| Scrim in | 0.2s fade | ease-out |
| Drawer out | instant (no exit animation) | — |

**Motion Off** (Tweaks) injects `*, *::before, *::after { animation: none !important; }`. CSS animations stop, but **JS-driven tickers and the Three.js auto-spin keep running**, and `prefers-reduced-motion` is not read. New motion must be CSS-based or check the motion setting, and the frozen frame must still read correctly.

---

## 11. Data visualisation conventions

- Plot points are **squares**, 4–16px, sized by magnitude. `hot` → accent fill, otherwise ink. Selected → 1.5px accent stroke.
- Axes: 1px `hairline`. Gridlines: `hairline-soft`, `strokeDasharray 2 3`. Tick marks: steel, 4px.
- Axis and ring labels: mono 7px steel. Axis titles: display 8px steel, letter-spacing 2.
- Trails: `hairline`, `strokeDasharray 1 3`, opacity 0.6.
- Hit targets for points: invisible 20 × 20 rect.
- Rotating chart layers rotate **only rings and sectors**. Labels and points stay upright.
- Log-scaled rings adapt to the data range (NEO radar `ringStopsLD`).
- Colour encodes state (hot / cool / dim), never series identity. There is no categorical palette.

---

## 12. Iconography

No icon system. Marks are:
- inline SVG, 1–2px stroke, `currentColor` or tokens (logo, header glyph, Tweaks chevron, Reset arrow);
- Unicode glyphs (§3.3);
- primitives (`HudReticle`, `HudRing`).

This misses the "all icons through the icon system" rule. If new icons are needed, set up a small `HudIcon` set first: 1px stroke, square caps, 10 / 12 / 16 sizes, colour via `tone`.

---

## 13. Accessibility status

| Area | Status |
|---|---|
| Colour contrast | ink, ink-dim, steel, accent (both values), cool all pass 4.5:1 on `#0a0a0a`. `steel-dim` (2.4:1) is non-text only. `accent-2` passes at 4.6:1. Accent text on hover tint and `bg` on solid accent (6.0:1) pass. |
| Text size | 7–8px labels are below practical legibility. Treat 9px as the floor for new text and 10px for anything a user must read to act. |
| Keyboard | Only tabs, globe toggle, Reset, drawer Close and Tweaks toggle are real `<button>`s. Clickable cards, rows and plot points are `<div>`/`<rect>` with `onClick`. No `Esc` to close the drawer, no focus trap, no focus return. |
| Screen readers | No landmarks, no `aria-live` for ticking values, decorative SVG not hidden, drawer lacks `role="dialog"`. Tooltips are hover-only. |
| Motion | See §10. `prefers-reduced-motion` not honoured. |

Known debt, not established patterns. Don't copy the `<div onClick>` approach into new components.

---

## 14. Known gaps and token debt

1. **No Figma source of truth.** Tokens exist only in CSS. No component, spacing, radius, motion or type tokens.
2. **Accent drift.** CSS default `#e87a2a` vs runtime default `#ff4d1f`. Hardcoded `rgba(232,122,42,…)` tints don't follow the Tweak (§2.3).
3. **Untokenised literals:** `#1a1a1a` strip, overlay blacks, scrim, media black (§2.4). The Tweaks panel is fully literal.
4. **Off-grid spacing:** 6 / 10 / 14 are pervasive. Snapping them changes density across every tab, so it needs a visual pass and is out of scope for this doc.
5. **Inline styles dominate.** `hud.css` classes (`.hud-label`, `.hud-value`, `.hud-chip`, `.hud-hair*`, `.hud-gap-*`) are mostly unused. JSX primitives inline the same values. Pick one path per concern.
6. **Unused primitives and tokens:** `HudCorner`, `HudHeader`, `HudDataRow`, `HudTicks`, `HudSparkline`, `HudBars`, `HudDivider`, `HudScanline`, `--hud-accent-2`, `--hud-panel`, `.hud-pulse`.
7. **No shared Button / Toggle / Tab primitive.** Three inline recipes (§8.4).
8. **Missing states:** focus-visible, pressed, disabled, empty, surfaced error/offline.
9. **No icon system** (§12).
10. **Desktop only:** no breakpoints, minimum usable width roughly 1280px.

---

## 15. Proposed Figma variable mapping

For when the Figma library is created. Code names stay as they are; Figma uses slash paths. This is a proposal only, so don't rename CSS variables until Figma exists.

| Figma variable | CSS today |
|---|---|
| `color/bg/base` | `--hud-bg` |
| `color/bg/deep` | `--hud-bg-deep` |
| `color/bg/panel` | `--hud-panel` |
| `color/bg/strip` *(new)* | `#1a1a1a` |
| `color/bg/overlay` *(new)* | `rgba(10,10,10,0.92)` |
| `color/bg/scrim` *(new)* | `rgba(0,0,0,0.5)` |
| `color/text/primary` | `--hud-ink` |
| `color/text/secondary` | `--hud-ink-dim` |
| `color/text/label` | `--hud-steel` |
| `color/text/disabled` | `--hud-steel-dim` |
| `color/accent/hot` | `--hud-accent` |
| `color/accent/alert` | `--hud-accent-2` |
| `color/accent/cool` | `--hud-cool` |
| `color/border/hairline` | `--hud-hairline` |
| `color/border/hairline-soft` | `--hud-hairline-soft` |
| `color/grid/line` · `color/grid/dot` | `--hud-grid` · `--hud-grid-2` |
| `font/display` · `font/sans` · `font/mono` | `--font-*` |
| `space/1…6` = 4 · 8 · 12 · 16 · 20 · 24 | `.hud-gap-*` (partial) |

Component props to mirror in Figma: `tone` (`ink · steel · hot · cool`), `size`, `solid` (Chip), `spin` (Ring/Radar).

---

## 16. Checklist for new UI

- [ ] Colours from `var(--hud-*)` only. Accent tints derived from the token, not `rgba(232,122,42,…)`.
- [ ] Text through `HudLabel` / `HudValue` / `HudMono` with the shared `tone` vocabulary. Numbers tabular.
- [ ] Labels UPPERCASE with `·` separators. New science terms added to `GLOSSARY` and wrapped in `Tip`.
- [ ] Spacing 4 / 8 / 12 / 16 / 24. No radius. 1px hairlines.
- [ ] Brackets only on instrumented groups. One accent-filled header per screen at most.
- [ ] Clickable items: real `<button>` or `role="button"` + `tabIndex` + key handler, `.hud-clickable` hover, a visible focus ring, and a drawer detail view.
- [ ] Motion: CSS animation, linear for ambient loops, ≤ 0.25s ease-out for responses. Verify with Motion Off.
- [ ] Loading renders baked data first. Failure falls back visibly, not to a blank panel.
