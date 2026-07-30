# Coldline Quantum Frontend Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign `web/index.html` from a stacked-panel scrolling console into a
frost-hybrid, map-hero command console (icon rail + slide-out config drawer,
dominant map, tabbed right panel) with motivated GSAP motion, with zero
functional regressions.

**Architecture:** Single static HTML file (`web/index.html`), no build step,
no bundler. CSS is rewritten wholesale (new theme tokens, new layout grid).
Body markup is restructured into new layout regions but every existing
element keeps its `id` and is re-parented, never deleted or recreated. The
existing `<script>` block (state object `S`, `api()`, `renderPlan()`,
`renderDests()`, `renderEvent()`, all `$(...)` event wiring) is preserved
verbatim; new code is added for drawer open/close, tab switching, and GSAP
animation hooks inserted at specific points inside the existing render
functions.

**Tech Stack:** Vanilla HTML/CSS/JS, Leaflet (already a CDN dependency), GSAP
core + timeline (new CDN dependency, same pattern as the existing Leaflet
`<script src="https://unpkg.com/...">` tags).

## Global Constraints

- Zero changes to element `id`s, the `S` state object, `api()` calls, or
  existing event listener wiring (`spec: docs/superpowers/specs/2026-07-30-frontend-redesign-design.md`).
- Theme: off-black graphite `#0A0C10` base, single ice-cyan accent `#7DD8E8`
  for primary actions/focus/live-status only. Functional colors (rose/amber/
  emerald for late/warn/success semantics) unchanged.
- One radius scale: 12px soft on cards/panels, pill only on segmented
  controls, tabs, and the primary CTA.
- Typography unchanged: Plus Jakarta Sans (UI) + JetBrains Mono (numbers).
  No font swap.
- All GSAP animations wrapped in `gsap.matchMedia()` keyed to
  `prefers-reduced-motion`; reduced-motion branch uses `duration: 0` / no
  stagger.
- Animated properties limited to `transform` and `opacity` only.
- No new dependency beyond GSAP (core + timeline, no other GSAP plugins
  needed for this scope).
- No changes to `app.py`, `src/`, `optimize/`, `predict/decay.py`, or API
  contracts.
- Out of scope: re-theming functional/semantic colors or the temperature-band
  color scale.

## Verification Method

This is a static HTML page served by `app.py` (per project memory: `python
app.py`, port 8000) with no JS test harness. Each task below verifies with:
1. A **grep-based structural check** — confirms every `id` the JS depends on
   (from Global Constraints) still exists in the markup after the edit. Run
   with the Grep tool, not by re-reading the whole file.
2. A **manual browser check** — start the app (`python app.py`), open
   `http://localhost:8000`, exercise the specific interaction named in the
   task, confirm expected visual/behavioral result. Use the `run` skill to
   drive this if available; otherwise instruct the user to check manually and
   report back before the task's commit step.

---

### Task 1: Theme tokens, base reset, and typography

**Files:**
- Modify: `web/index.html:15-48` (the `:root` variable block and `* { }` /
  `html, body { }` base reset)

**Interfaces:**
- Produces: new CSS custom properties consumed by every later task —
  `--bg-graphite`, `--bg-glass`, `--bg-glass-hover`, `--border-hairline`,
  `--border-hairline-strong`, `--accent-ice`, `--glow-ice`, `--ink-primary`,
  `--ink-secondary`, `--ink-muted`, `--radius-soft` (12px), `--radius-pill`
  (999px), `--font-sans`, `--font-mono` (unchanged font-family values).

- [ ] **Step 1: Replace the `:root` token block**

Replace `web/index.html` lines 15-48 (from `:root {` through the closing
`}` before `* { box-sizing: border-box...`) with:

```css
:root {
  --bg-graphite: #0A0C10;
  --bg-graphite-raised: #0F131A;
  --bg-glass: rgba(255, 255, 255, 0.035);
  --bg-glass-hover: rgba(255, 255, 255, 0.06);
  --bg-sunk: rgba(4, 6, 10, 0.85);
  --bg-drawer: rgba(12, 15, 21, 0.92);

  --border-hairline: rgba(255, 255, 255, 0.08);
  --border-hairline-strong: rgba(255, 255, 255, 0.14);
  --border-focus: rgba(125, 216, 232, 0.55);

  --ink-primary: #F1F5F9;
  --ink-secondary: #93A1B5;
  --ink-muted: #5B6576;

  --accent-ice: #7DD8E8;
  --accent-ice-dim: rgba(125, 216, 232, 0.14);
  --glow-ice: rgba(125, 216, 232, 0.25);

  --accent-emerald: #10B981;
  --accent-amber: #F59E0B;
  --accent-rose: #F43F5E;
  --accent-violet: #8B5CF6;

  --glow-emerald: rgba(16, 185, 129, 0.25);
  --glow-rose: rgba(244, 63, 94, 0.25);

  --font-sans: 'Plus Jakarta Sans', system-ui, -apple-system, sans-serif;
  --font-mono: 'JetBrains Mono', monospace;

  --radius-soft: 12px;
  --radius-tight: 8px;
  --radius-pill: 999px;

  --shadow-panel: 0 12px 32px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

@media (prefers-reduced-transparency: reduce) {
  :root {
    --bg-glass: #111620;
    --bg-drawer: #0F131A;
  }
}

* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  height: 100%;
  background-color: var(--bg-graphite);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 14px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
  overflow-x: hidden;
}
```

Note: this removes the dotted-radial background pattern and the two animated
ambient-glow `body::before`/`body::after` pseudo-elements from the old
theme (`web/index.html:54-78` in the original) — the frost-hybrid direction
uses a flat graphite base with glass panels for depth, not a glowing gradient
backdrop. Delete the old `body::before`, `body::after`, and `@keyframes
pulseGlow` block entirely (they referenced `--accent-cyan`/`--accent-purple`
variables that no longer exist).

- [ ] **Step 2: Grep-check every JS-referenced id is untouched by this edit**

Run:
```
grep -oE 'id="[a-z-]+"' web/index.html | sort -u
```
Expected: same set of ids as before this task (this task only touches the
`:root` token block and base reset, lines above the `<body>` — no ids live
in that range, so the set must be byte-for-byte identical to a pre-edit
capture). Compare against a pre-edit capture taken before Step 1.

- [ ] **Step 3: Manual check**

Start `python app.py`, load `http://localhost:8000`. Page should render with
a solid off-black background (no visible console errors about undefined CSS
variables — check DevTools console). Existing layout will look visually
broken/unstyled in places until later tasks land; that's expected at this
stage. Confirm no JS errors in console (this task made no JS changes, so any
error indicates a CSS syntax mistake, e.g. unmatched brace).

- [ ] **Step 4: Commit**

```bash
git add web/index.html
git commit -m "style: replace theme tokens with frost-hybrid palette"
```

---

### Task 2: New layout grid skeleton (header / icon rail / map / tabbed panel)

**Files:**
- Modify: `web/index.html:80-100` (`.app` and `.topbar` structural CSS)
- Modify: `web/index.html:391-587` (body markup: `.app` container through
  `</main>`, i.e. everything between `<div class="app">` and the closing
  `</div>` before the `<script>` tag)

**Interfaces:**
- Consumes: theme tokens from Task 1 (`--bg-graphite`, `--border-hairline`,
  etc.)
- Produces: new top-level DOM regions consumed by Tasks 3-6 —
  `.console` (root grid), `.console-header`, `.icon-rail`, `.map-hero`,
  `.side-panel` with child `.side-tabs` and `.side-tab-content`. Every
  element that existing JS reads by `id` (`depot-name`, `city`, `start`,
  `hours`, `weather-mode`, `high`, `high-field`, `trucks`, `pallets`,
  `speed`, `policy`, `effort`, `solver`, `plan-btn`, `load-sample`,
  `clear-all`, `map`, `dest-list`, `results`, `event-panel`, `event-kind`,
  `event-btn`, `event-results`, `busy`, `s-lines`, `s-pallets`, `s-weather`,
  `s-value`) must be present somewhere in the new markup — see Step 1 for
  exact placement.

- [ ] **Step 1: Replace layout grid CSS**

Replace `web/index.html` lines 80-100 (`.app { ... }` through the end of
`.topbar { ... }`, i.e. the two rule blocks starting at `/* Main Grid Layout
*/`) with:

```css
/* Console Grid Layout: header / icon-rail + map-hero + side-panel */
.console {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr) 380px;
  grid-template-rows: 64px minmax(0, 1fr);
  height: 100vh;
}

.console-header {
  grid-column: 1 / -1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: var(--bg-graphite-raised);
  backdrop-filter: blur(20px);
  border-bottom: 1px solid var(--border-hairline);
  z-index: 100;
}

.icon-rail {
  background: var(--bg-graphite-raised);
  border-right: 1px solid var(--border-hairline);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding-top: 20px;
  position: relative;
  z-index: 50;
}

.map-hero {
  position: relative;
  min-width: 0;
  min-height: 0;
}
#map { height: 100%; width: 100%; background: var(--bg-graphite); }

.side-panel {
  background: var(--bg-graphite-raised);
  border-left: 1px solid var(--border-hairline);
  display: flex;
  flex-direction: column;
  min-height: 0;
}
```

- [ ] **Step 2: Replace body markup structure**

Replace `web/index.html` lines 391-587 (from `<div class="app">` through the
`</div>` that closes it, immediately before `<script src="https://unpkg.com/
leaflet...">`) with the skeleton below. All inner form fields, buttons, and
content containers are carried over **verbatim by id** from the original
file — this step only moves their parent structure; Tasks 3-6 restyle their
inner markup/CSS classes but must not change their `id` attributes.

```html
<div class="console">
  <!-- Header: filled in by Task 3 -->
  <header class="console-header" id="console-header"></header>

  <!-- Icon rail: filled in by Task 4 -->
  <nav class="icon-rail" id="icon-rail"></nav>

  <!-- Map hero -->
  <div class="map-hero">
    <div id="map"></div>
  </div>

  <!-- Side panel: filled in by Task 6 -->
  <aside class="side-panel" id="side-panel"></aside>
</div>

<!-- Config drawer: filled in by Task 4, sits above .console via position:fixed -->
<div id="config-drawer" class="config-drawer" hidden></div>
```

Note: the map's inner content (Leaflet target div `id="map"`) is preserved
exactly; only its wrapping panel chrome (`.panel`, `.panel-header` with
"Load Sample Shift"/"Clear All" buttons) moves — those two buttons
(`load-sample`, `clear-all`) relocate into the header per Task 3, since the
map no longer has its own panel header in the map-hero layout.

- [ ] **Step 3: Grep-check all required ids survive this restructure**

Run before Step 2 (capture baseline) and after (capture post-edit), then
diff:
```
grep -oE 'id="[a-z0-9-]+"' web/index.html | sort -u > /tmp/ids-before.txt
# (after edit)
grep -oE 'id="[a-z0-9-]+"' web/index.html | sort -u > /tmp/ids-after.txt
diff /tmp/ids-before.txt /tmp/ids-after.txt
```
Expected: no `<` lines (nothing removed) at this stage other than ids that
Task 3/4/6 have not yet re-added (`depot-name`, `city`, `start`, `hours`,
`weather-mode`, `high`, `high-field`, `trucks`, `pallets`, `speed`,
`policy`, `effort`, `solver`, `plan-btn`, `load-sample`, `clear-all`,
`dest-list`, `results`, `event-panel`, `event-kind`, `event-btn`,
`event-results`, `busy`, `s-lines`, `s-pallets`, `s-weather`, `s-value`
temporarily absent is expected — they get re-added in Tasks 3, 4, and 6).
This step's placeholder skeleton intentionally omits them; the diff is
informational, not a pass/fail gate, until Task 6 completes. Confirm `map`
id is present (it must survive this step, since it's placed directly in
Step 2's skeleton).

- [ ] **Step 4: Manual check**

Start `python app.py`, load page. Expect: header bar, empty icon rail
strip, map area (Leaflet won't initialize yet — `initMap()` runs in the
`start()` IIFE at the bottom of the script and appends to `#map`, which
still exists, so the map SHOULD still render). Confirm no console errors
about missing `#map`. Sidebar/rail/drawer will be visually empty until
later tasks — expected.

- [ ] **Step 5: Commit**

```bash
git add web/index.html
git commit -m "refactor: restructure layout into map-hero console grid"
```

---

### Task 3: Header — brand, inline KPI strip, live status pill, map toolbar buttons

**Files:**
- Modify: `web/index.html` — add CSS rules after the `.console-header` block
  from Task 1/2
- Modify: `web/index.html` — fill `<header class="console-header"
  id="console-header">` (currently empty from Task 2)

**Interfaces:**
- Consumes: `.console-header` region from Task 2, theme tokens from Task 1
- Produces: `#s-lines`, `#s-pallets`, `#s-weather`, `#s-value` restored
  (consumed by existing `updateTotals()` in the script, unchanged), plus
  `#load-sample` and `#clear-all` buttons restored (consumed by existing
  `$('load-sample').onclick` / `$('clear-all').onclick` handlers, unchanged),
  plus new `#depot-name-header` is NOT created — `depot-name` input itself
  moves into the config drawer in Task 4, not the header.

- [ ] **Step 1: Add header content CSS**

Add after the `.side-panel { ... }` rule from Task 2:

```css
.brand { display: flex; align-items: center; gap: 12px; }
.brand-mark {
  width: 32px; height: 32px; border-radius: var(--radius-tight);
  background: var(--accent-ice);
  display: flex; align-items: center; justify-content: center;
}
.brand-mark svg { width: 18px; height: 18px; fill: var(--bg-graphite); }
.brand h1 { font-size: 16px; font-weight: 700; letter-spacing: -0.01em; }

.kpi-strip { display: flex; align-items: center; gap: 28px; }
.kpi-strip .kpi { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; }
.kpi-strip .kpi label { font-size: 10px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--ink-muted); font-weight: 700; }
.kpi-strip .kpi value { font-family: var(--font-mono); font-size: 15px; font-weight: 700; }

.header-actions { display: flex; align-items: center; gap: 12px; }

.status-pill {
  display: flex; align-items: center; gap: 8px; padding: 6px 14px;
  border-radius: var(--radius-pill); background: var(--accent-ice-dim);
  border: 1px solid rgba(125, 216, 232, 0.28);
  font-size: 12px; color: var(--accent-ice); font-weight: 600;
}
.status-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent-ice); }

button.btn-ghost {
  padding: 7px 13px; border: 1px solid var(--border-hairline); border-radius: var(--radius-tight);
  background: var(--bg-glass); color: var(--ink-primary); font-weight: 600; font-size: 12.5px;
  cursor: pointer; transition: background 0.2s ease, border-color 0.2s ease, transform 0.15s ease;
}
button.btn-ghost:hover { background: var(--bg-glass-hover); border-color: var(--border-hairline-strong); }
button.btn-ghost:active { transform: scale(0.98); }
```

- [ ] **Step 2: Fill in header markup**

Replace `<header class="console-header" id="console-header"></header>` with:

```html
<header class="console-header" id="console-header">
  <div class="brand">
    <div class="brand-mark">
      <svg viewBox="0 0 24 24"><path d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"/></svg>
    </div>
    <h1>Coldline Quantum</h1>
  </div>

  <div class="kpi-strip">
    <div class="kpi"><label>Lines</label><value id="s-lines">0</value></div>
    <div class="kpi"><label>Pallets</label><value id="s-pallets">0</value></div>
    <div class="kpi"><label>Cargo Value</label><value id="s-value">$0</value></div>
    <span id="s-weather" hidden>--°C</span>
  </div>

  <div class="header-actions">
    <button id="load-sample" class="btn-ghost">Load Sample Shift</button>
    <button id="clear-all" class="btn-ghost">Clear All</button>
    <div class="status-pill"><div class="status-dot"></div><span>Live</span></div>
  </div>
</header>
```

`#s-weather` is preserved as a hidden node (never written to by any current
JS — `grep -n "s-weather" web/index.html` before this task confirms it is
declared but never assigned a value anywhere in `<script>`) so the
"zero id changes" constraint holds without adding visual clutter the
approved Figma mockup didn't show.

- [ ] **Step 3: Grep-check ids restored**

```
grep -oE 'id="(s-lines|s-pallets|s-weather|s-value|load-sample|clear-all)"' web/index.html | sort -u
```
Expected: all 6 ids present exactly once each.

- [ ] **Step 4: Manual check**

Start `python app.py`, load page. Confirm header shows brand mark + title,
KPI values (all `0`/`$0` until a plan runs — this matches current
behavior), Live pill, and the two buttons. Click "Load Sample Shift" —
confirm existing `$('load-sample').onclick` handler still fires (it adds 5
destinations and fits the map bounds) since the button's `id` is unchanged.
Click "Clear All" — confirm destinations clear.

- [ ] **Step 5: Commit**

```bash
git add web/index.html
git commit -m "feat: restyle header with inline KPI strip and live status pill"
```

---

### Task 4: Icon rail + slide-out config drawer

**Files:**
- Modify: `web/index.html` — add CSS for `.icon-rail` buttons and
  `.config-drawer`
- Modify: `web/index.html` — fill `<nav class="icon-rail" id="icon-rail">`
  and `<div id="config-drawer">`
- Modify: `web/index.html` — add drawer open/close JS at the end of the
  existing `<script>` block, before the `(async function start() {...})()`
  IIFE

**Interfaces:**
- Consumes: `.icon-rail`/`#config-drawer` regions from Task 2
- Produces: `depot-name`, `city`, `start`, `hours`, `weather-mode`, `high`,
  `high-field`, `trucks`, `pallets`, `speed`, `policy`, `effort`, `solver`,
  `plan-btn` all restored inside the drawer (consumed unchanged by
  existing script code: `$('weather-mode').onchange`, `$('city').onchange`,
  `$('depot-name').oninput`, `wireChoice('policy', 'policy')`,
  `wireChoice('effort', 'effort')`, `$('plan-btn').onclick`). Produces a new
  function `openDrawer(name)` / `closeDrawer()` consumed by Task 8's GSAP
  hook (drawer slide animation) and by the icon rail's own click handlers
  defined in this task.

- [ ] **Step 1: Add icon rail + drawer CSS**

```css
.rail-icon {
  width: 36px; height: 36px; border-radius: var(--radius-tight);
  background: var(--bg-glass); border: 1px solid transparent;
  display: flex; align-items: center; justify-content: center;
  cursor: pointer; color: var(--ink-secondary);
  transition: background 0.2s ease, color 0.2s ease, transform 0.15s ease;
}
.rail-icon:hover { background: var(--bg-glass-hover); color: var(--ink-primary); }
.rail-icon:active { transform: scale(0.94); }
.rail-icon[aria-pressed="true"] {
  background: var(--accent-ice-dim); border-color: rgba(125, 216, 232, 0.3); color: var(--accent-ice);
}
.rail-icon.rail-run { margin-top: auto; margin-bottom: 20px; background: var(--accent-ice); color: var(--bg-graphite); }
.rail-icon.rail-run:hover { filter: brightness(1.1); }

.config-drawer {
  position: fixed; top: 64px; left: 64px; bottom: 0; width: 340px;
  background: var(--bg-drawer); backdrop-filter: blur(24px);
  border-right: 1px solid var(--border-hairline-strong);
  box-shadow: var(--shadow-panel);
  padding: 20px; overflow-y: auto; z-index: 80;
}
.config-drawer[hidden] { display: none; }
.drawer-section { display: none; }
.drawer-section.active { display: block; }
.drawer-title {
  font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em;
  color: var(--accent-ice); margin-bottom: 16px;
}
.field { margin-bottom: 14px; }
.field:last-child { margin-bottom: 0; }
.field label { display: block; font-size: 12px; font-weight: 600; color: var(--ink-secondary); margin-bottom: 6px; }
input, select {
  width: 100%; background: var(--bg-sunk); border: 1px solid var(--border-hairline);
  border-radius: var(--radius-tight); padding: 9px 12px; color: var(--ink-primary);
  font-family: var(--font-sans); font-size: 13px; transition: border-color 0.2s ease, box-shadow 0.2s ease;
}
input:focus, select:focus { border-color: var(--accent-ice); outline: none; box-shadow: 0 0 0 3px var(--glow-ice); }
input[type=number] { font-family: var(--font-mono); }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }

.segmented {
  display: flex; background: var(--bg-sunk); padding: 3px;
  border-radius: var(--radius-tight); border: 1px solid var(--border-hairline);
}
.segmented button {
  flex: 1; border: none; background: transparent; padding: 7px 10px; border-radius: 6px;
  color: var(--ink-secondary); font-size: 12px; font-weight: 600; cursor: pointer; transition: all 0.2s ease;
}
.segmented button[aria-pressed="true"] { background: var(--accent-ice); color: var(--bg-graphite); font-weight: 700; }
.segmented button:hover:not([aria-pressed="true"]) { color: var(--ink-primary); background: var(--bg-glass-hover); }

button.btn-primary {
  width: 100%; padding: 13px 20px; border: none; border-radius: var(--radius-pill);
  background: var(--accent-ice); color: var(--bg-graphite); font-weight: 700; font-size: 14px; cursor: pointer;
  box-shadow: 0 4px 20px var(--glow-ice); transition: transform 0.2s ease, filter 0.2s ease;
  display: flex; align-items: center; justify-content: center; gap: 10px; margin-top: 18px;
}
button.btn-primary:hover:not(:disabled) { transform: translateY(-1px); filter: brightness(1.08); }
button.btn-primary:active:not(:disabled) { transform: translateY(0); }
button.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }

.warning-box {
  display: flex; gap: 10px; padding: 12px 14px; background: rgba(245, 158, 11, 0.1);
  border: 1px solid rgba(245, 158, 11, 0.3); border-radius: var(--radius-tight);
  font-size: 12px; color: var(--accent-amber); margin-top: 10px;
}
```

- [ ] **Step 2: Fill in icon rail markup**

```html
<nav class="icon-rail" id="icon-rail">
  <div class="rail-icon" data-drawer="environment" title="Depot & Environment" aria-pressed="false">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
  </div>
  <div class="rail-icon" data-drawer="fleet" title="Reefer Fleet" aria-pressed="false">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/></svg>
  </div>
  <div class="rail-icon" data-drawer="policy" title="QUBO Policy" aria-pressed="false">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>
  </div>
  <div class="rail-icon rail-run" id="plan-btn" title="Run QUBO Optimization">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="5 3 19 12 5 21 5 3"/></svg>
  </div>
</nav>

<div id="config-drawer" class="config-drawer" hidden>
  <div class="drawer-section" data-section="environment">
    <div class="drawer-title">Depot & Environment</div>
    <div class="field"><label>Depot Hub Name</label><input id="depot-name" value="Al Quoz Cold Hub"></div>
    <div class="field">
      <label>Location & Ambient Profile</label>
      <select id="city">
        <option value="dubai" selected>Dubai (Hot Summer Baseline)</option>
        <option value="rotterdam">Rotterdam (Chilled Coastal)</option>
        <option value="singapore">Singapore (Tropical Humid)</option>
      </select>
    </div>
    <div class="grid-2 field">
      <div><label>Shift Start (H)</label><input id="start" type="number" value="6" min="0" max="23"></div>
      <div><label>Shift Hours</label><input id="hours" type="number" value="10" min="1" max="24"></div>
    </div>
    <div class="field">
      <label>Weather Data Feed</label>
      <select id="weather-mode">
        <option value="live" selected>Live Forecast API</option>
        <option value="manual">Manual Setpoint Override</option>
      </select>
    </div>
    <div class="field" id="high-field" hidden>
      <label>Peak Ambient Temp (°C)</label>
      <input id="high" type="number" value="42">
    </div>
  </div>

  <div class="drawer-section" data-section="fleet">
    <div class="drawer-title">Reefer Fleet Configuration</div>
    <div class="grid-2 field">
      <div><label>Reefer Trucks</label><input id="trucks" type="number" value="3" min="1" max="10"></div>
      <div><label>Pallets / Truck</label><input id="pallets" type="number" value="180" min="10" max="500"></div>
    </div>
    <div class="field"><label>Avg Transit Speed (km/h)</label><input id="speed" type="number" value="34" min="10" max="120"></div>
  </div>

  <div class="drawer-section" data-section="policy">
    <div class="drawer-title">QUBO Optimization Policy</div>
    <div class="field">
      <label>Objective Weighting</label>
      <div class="segmented" id="policy">
        <button data-v="cost">Cost Only</button>
        <button data-v="balanced" aria-pressed="true">Balanced</button>
        <button data-v="freshness">Freshness</button>
      </div>
    </div>
    <div class="field">
      <label>Annealing Precision</label>
      <div class="segmented" id="effort">
        <button data-v="quick">Quick</button>
        <button data-v="standard" aria-pressed="true">Standard</button>
        <button data-v="thorough">Deep</button>
      </div>
    </div>
    <div class="field">
      <label>Optimization Engine</label>
      <select id="solver">
        <option value="qubo" selected>Quantum-Inspired Annealer (Neal BQM)</option>
        <option value="ortools-spoilage">OR-Tools VRPTW (Spoilage-Aware)</option>
        <option value="ortools-cost">OR-Tools VRPTW (Distance-Only)</option>
      </select>
    </div>
  </div>
</div>
```

Note: `plan-btn` moves onto the rail itself as the "Run" icon rather than
living inside a drawer section — it's the primary action and per the
approved Figma mockup sits pinned to the bottom of the rail. Its `id` is
unchanged so `$('plan-btn').onclick = async () => {...}` in the existing
script keeps working; only its markup/class changes (no more `<span>` text
child — the button becomes icon-only with a `title` tooltip). Verify the
existing handler doesn't reference `$('plan-btn').querySelector('span')` or
similar — confirmed absent by inspection of `web/index.html:955-980` in the
original file (the handler only toggles `.disabled` and reads sibling
`#busy`).

- [ ] **Step 3: Add drawer open/close JS**

Add this block into the existing `<script>`, immediately before the line
`(async function start() {` (the final IIFE):

```javascript
/* Icon Rail Drawer Wiring */
function openDrawer(name) {
  const drawer = $('config-drawer');
  const wasHidden = drawer.hidden;
  drawer.hidden = false;
  drawer.querySelectorAll('.drawer-section').forEach(s => {
    s.classList.toggle('active', s.dataset.section === name);
  });
  $('icon-rail').querySelectorAll('.rail-icon[data-drawer]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.drawer === name));
  });
  drawer.dataset.open = name;
  return wasHidden;
}
function closeDrawer() {
  $('config-drawer').hidden = true;
  $('config-drawer').dataset.open = '';
  $('icon-rail').querySelectorAll('.rail-icon[data-drawer]').forEach(b => b.setAttribute('aria-pressed', 'false'));
}
$('icon-rail').addEventListener('click', e => {
  const btn = e.target.closest('.rail-icon[data-drawer]');
  if (!btn) return;
  const name = btn.dataset.drawer;
  if ($('config-drawer').dataset.open === name) { closeDrawer(); return; }
  openDrawer(name);
});
document.addEventListener('click', e => {
  const drawer = $('config-drawer');
  if (drawer.hidden) return;
  if (drawer.contains(e.target) || e.target.closest('.rail-icon[data-drawer]')) return;
  closeDrawer();
});
```

This is additive-only: it does not modify any existing function, only adds
new top-level statements. `$` is already defined earlier in the script
(`function $(id) { return document.getElementById(id); }`).

- [ ] **Step 4: Grep-check drawer-relocated ids restored**

```
grep -oE 'id="(depot-name|city|start|hours|weather-mode|high|high-field|trucks|pallets|speed|policy|effort|solver|plan-btn)"' web/index.html | sort -u
```
Expected: all 14 ids present exactly once each.

- [ ] **Step 5: Manual check**

Start `python app.py`, load page. Click each of the three top rail icons
(Environment/Fleet/Policy) — confirm the drawer opens showing only that
section's fields, previous section hides. Click the same icon again —
confirm drawer closes. Click outside the drawer — confirm it closes.
Change city dropdown inside the drawer — confirm existing `$('city')
.onchange` still re-centers the map (this exercises that `city` id and its
handler are untouched). Toggle weather-mode to "Manual Setpoint Override" —
confirm `#high-field` un-hides (exercises `$('weather-mode').onchange`
handler unchanged). Click the rail's Run icon — confirm the existing
`plan-btn` click handler still fires (will error without destinations
loaded — that's existing behavior, not a regression; load sample first via
the header button from Task 3, then click Run and confirm a plan attempt
fires, i.e. `#busy` shows since `$('busy').style.display = 'flex'` still
executes).

- [ ] **Step 6: Commit**

```bash
git add web/index.html
git commit -m "feat: add icon rail with slide-out config drawer, replacing always-open sidebar"
```

---

### Task 5: Map hero visual polish

**Files:**
- Modify: `web/index.html` — Leaflet popup/pin CSS only (no JS changes;
  `initMap()`, `drawPins()`, `drawRoutes()` are untouched)

**Interfaces:**
- Consumes: `.map-hero` region from Task 2, `#map` div (unchanged id)
- Produces: nothing new — this task is CSS-only restyling of the existing
  Leaflet popup chrome to match the frost-hybrid theme. No new interface
  for later tasks.

- [ ] **Step 1: Restyle Leaflet popups to match theme**

Add:

```css
.leaflet-container { font-family: var(--font-sans); background: var(--bg-graphite) !important; }
.leaflet-popup-content-wrapper {
  background: var(--bg-drawer); backdrop-filter: blur(16px);
  border: 1px solid var(--border-hairline-strong); color: var(--ink-primary);
  border-radius: var(--radius-tight); box-shadow: var(--shadow-panel);
}
.leaflet-popup-tip { background: var(--bg-drawer); }
.leaflet-control-zoom a {
  background: var(--bg-drawer) !important; color: var(--ink-primary) !important;
  border: 1px solid var(--border-hairline) !important;
}
```

- [ ] **Step 2: Grep-check `#map` id and Leaflet script tags untouched**

```
grep -n 'id="map"' web/index.html
grep -n 'leaflet' web/index.html
```
Expected: `id="map"` present once; both Leaflet `<link>` and `<script>`
CDN tags from the original file still present, unmodified.

- [ ] **Step 3: Manual check**

Start `python app.py`, load page, load sample shift (header button). Click a
map pin — confirm popup shows destination name and cargo lines (exercises
`drawPins()`'s `bindPopup` call, unchanged) styled with the new dark glass
popup chrome instead of the old default Leaflet white popup.

- [ ] **Step 4: Commit**

```bash
git add web/index.html
git commit -m "style: restyle Leaflet map chrome for frost-hybrid theme"
```

---

### Task 6: Tabbed side panel (Manifest / Results / Events)

**Files:**
- Modify: `web/index.html` — add `.side-tabs`/`.side-tab-content` CSS plus
  restyled versions of `.dest-card`, `.metrics-grid`, `.ladder-container`,
  `.trucks-grid`, `.truck-card`, `.disruption-banner` (carried over from the
  original theme, restyled to frost-hybrid tokens, structurally unchanged
  since `renderDests()`/`renderPlan()`/`renderEvent()` generate this HTML via
  `innerHTML` and must keep matching selectors)
- Modify: `web/index.html` — fill `<aside class="side-panel" id="side-panel">`
- Modify: `web/index.html` — add tab-switch JS before the final IIFE

**Interfaces:**
- Consumes: `.side-panel` region from Task 2
- Produces: `#dest-list`, `#results`, `#event-panel`, `#event-kind`,
  `#event-btn`, `#event-results`, `#busy` all restored (consumed unchanged
  by `renderDests()`, `renderPlan()`, `renderEvent()`, `$('event-btn')
  .onclick`). Produces `switchTab(name)` function consumed by Task 8's tab
  cross-fade animation hook, and by `renderPlan()`'s additive hook (Task 8
  auto-switches to the Results tab when a plan completes).

- [ ] **Step 1: Add tab CSS + restyled content-card CSS**

```css
.side-tabs {
  display: flex; gap: 2px; padding: 12px; border-bottom: 1px solid var(--border-hairline);
}
.side-tab {
  flex: 1; text-align: center; padding: 8px 10px; border-radius: var(--radius-tight);
  font-size: 12.5px; font-weight: 600; color: var(--ink-secondary); cursor: pointer;
  background: transparent; border: none; transition: background 0.2s ease, color 0.2s ease;
}
.side-tab[aria-selected="true"] { background: var(--accent-ice-dim); color: var(--accent-ice); }
.side-tab:hover:not([aria-selected="true"]) { background: var(--bg-glass-hover); color: var(--ink-primary); }

.side-tab-panels { flex: 1; min-height: 0; overflow-y: auto; padding: 18px; }
.tab-pane { display: none; }
.tab-pane.active { display: block; }

.dest-card {
  background: var(--bg-glass); border: 1px solid var(--border-hairline);
  border-radius: var(--radius-soft); margin-bottom: 12px; overflow: hidden;
}
.dest-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 14px; border-bottom: 1px solid var(--border-hairline);
}
.dest-head input {
  background: transparent; border: 1px solid transparent; font-weight: 700; font-size: 14px;
  width: 55%; color: var(--ink-primary); padding: 4px 6px; border-radius: 6px;
}
.dest-head input:focus { background: var(--bg-sunk); border-color: var(--border-focus); }
.dest-coords { font-family: var(--font-mono); font-size: 11px; color: var(--ink-muted); }
.dest-lines { padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.line-row { display: grid; grid-template-columns: 1.2fr 70px 1fr auto; gap: 8px; align-items: center; }

.chip {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px; border-radius: var(--radius-pill);
  background: var(--bg-glass); border: 1px solid var(--border-hairline); font-size: 11.5px;
}
.chip .band { width: 16px; height: 5px; border-radius: 10px; }
.chip b { font-family: var(--font-mono); font-size: 10.5px; color: var(--accent-ice); }

button.btn-danger {
  padding: 5px 9px; border: 1px solid rgba(244, 63, 94, 0.3); border-radius: var(--radius-tight);
  background: rgba(244, 63, 94, 0.1); color: var(--accent-rose); font-size: 11.5px; font-weight: 600;
  cursor: pointer; transition: background 0.2s ease;
}
button.btn-danger:hover { background: rgba(244, 63, 94, 0.22); }

.metrics-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 18px; }
.metric-card {
  padding: 4px 0; display: flex; flex-direction: column; gap: 3px;
  border-top: 1px solid var(--border-hairline);
}
.metric-card label { font-size: 10px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--ink-muted); font-weight: 700; }
.metric-card value { font-family: var(--font-mono); font-size: 19px; font-weight: 800; }
.metric-card sub { font-size: 10.5px; color: var(--ink-secondary); }

.ladder-container {
  background: var(--bg-sunk); border-radius: var(--radius-soft);
  border: 1px solid var(--border-hairline); padding: 16px; margin-bottom: 18px;
}
.ladder { display: grid; grid-template-columns: 48px minmax(0, 1fr); }
.scale { position: relative; border-right: 1px solid var(--border-hairline); }
.scale span { position: absolute; right: 10px; transform: translateY(-50%); font-family: var(--font-mono); font-size: 10px; color: var(--ink-muted); font-weight: 600; }
.rungs { position: relative; }
.rung { position: absolute; left: 0; right: 0; transform: translateY(-50%); display: flex; align-items: center; gap: 8px; padding-left: 14px; }
.rung .dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
.rung .who { font-family: var(--font-mono); font-size: 12px; font-weight: 700; }
.rung .chips { display: flex; gap: 4px; flex-wrap: wrap; }

.trucks-grid { display: flex; flex-direction: column; gap: 14px; }
.truck-card {
  background: var(--bg-glass); border: 1px solid var(--border-hairline);
  border-radius: var(--radius-soft); padding: 14px; display: flex; flex-direction: column; gap: 12px;
}
.truck-head { display: flex; align-items: center; gap: 12px; }
.truck-temp-badge {
  width: 40px; height: 40px; border-radius: var(--radius-tight); display: flex;
  align-items: center; justify-content: center; font-family: var(--font-mono);
  font-size: 14px; font-weight: 800; color: var(--bg-graphite);
}
.truck-title b { font-size: 13.5px; font-weight: 700; display: block; }
.truck-title span { font-size: 11px; color: var(--ink-secondary); font-family: var(--font-mono); }

.progress-bar { width: 100%; height: 6px; background: var(--bg-sunk); border-radius: 10px; overflow: hidden; }
.progress-fill { height: 100%; background: var(--accent-ice); border-radius: 10px; transition: width 0.6s ease; }

.stop-list { display: flex; flex-direction: column; gap: 6px; }
.stop-item {
  display: flex; align-items: center; justify-content: space-between; padding: 9px 10px;
  background: var(--bg-sunk); border-radius: var(--radius-tight); font-size: 12px;
}
.stop-time { font-family: var(--font-mono); font-weight: 700; color: var(--accent-ice); }
.stop-time.late { color: var(--accent-rose); }
.stop-info b { font-weight: 600; }
.stop-info span { font-size: 10.5px; color: var(--ink-muted); display: block; }
.stop-qual { font-family: var(--font-mono); font-weight: 700; }

.disruption-banner {
  background: rgba(244, 63, 94, 0.06); border: 1px solid rgba(244, 63, 94, 0.25);
  border-radius: var(--radius-soft); padding: 16px; margin-top: 16px;
}
.disruption-banner h4 { color: var(--accent-rose); font-size: 13.5px; font-weight: 700; margin-bottom: 10px; display: flex; align-items: center; gap: 8px; }

.spinner-pulse {
  width: 16px; height: 16px; border-radius: 50%; background: var(--accent-ice);
  animation: pulse-ring 1.1s ease-in-out infinite;
}
@keyframes pulse-ring {
  0%, 100% { transform: scale(0.7); opacity: 0.5; }
  50% { transform: scale(1); opacity: 1; }
}

::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--border-hairline-strong); border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: var(--accent-ice); }
```

- [ ] **Step 2: Fill in side panel markup**

```html
<aside class="side-panel" id="side-panel">
  <div class="side-tabs" role="tablist">
    <button class="side-tab" data-tab="manifest" aria-selected="true">Manifest</button>
    <button class="side-tab" data-tab="results" aria-selected="false">Results</button>
    <button class="side-tab" data-tab="events" aria-selected="false">Events</button>
  </div>
  <div class="side-tab-panels">
    <div class="tab-pane active" data-pane="manifest">
      <div id="dest-list"></div>
    </div>
    <div class="tab-pane" data-pane="results">
      <div id="busy" data-on="0" style="display:none; align-items:center; gap:8px; font-size:12px; color:var(--accent-ice); margin-bottom:14px;">
        <div class="spinner-pulse"></div> Annealing BQM Matrix...
      </div>
      <div id="results">
        <div style="text-align:center; padding:32px 12px; color:var(--ink-muted);">
          <p style="font-size:13px; color:var(--ink-primary); margin-bottom:6px; font-weight:700;">No Active Optimization Run</p>
          <p style="font-size:12px;">Load a sample shift, then run the optimizer to generate routes.</p>
        </div>
      </div>
    </div>
    <div class="tab-pane" data-pane="events">
      <div id="event-panel" class="disruption-banner" hidden>
        <h4>Simulate Real-Time Operational Disruptions</h4>
        <div style="display:flex; flex-direction:column; gap:10px;">
          <select id="event-kind">
            <option value="traffic">City-Wide Traffic Surge (+60% transit delay)</option>
            <option value="breakdown">Reefer Truck 1 Compressor Breakdown</option>
          </select>
          <button id="event-btn" class="btn-primary" style="margin-top:0;">Trigger Disruption & Re-Plan</button>
        </div>
        <div id="event-results" style="margin-top:14px;"></div>
      </div>
    </div>
  </div>
</aside>
```

- [ ] **Step 3: Add tab-switch JS**

Add into the existing `<script>`, immediately before the final IIFE (after
the drawer JS from Task 4):

```javascript
/* Side Panel Tab Wiring */
function switchTab(name) {
  document.querySelectorAll('.side-tab').forEach(t => t.setAttribute('aria-selected', String(t.dataset.tab === name)));
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.dataset.pane === name));
}
document.querySelector('.side-tabs').addEventListener('click', e => {
  const btn = e.target.closest('.side-tab');
  if (btn) switchTab(btn.dataset.tab);
});
```

- [ ] **Step 4: Grep-check all remaining ids restored**

```
grep -oE 'id="(dest-list|results|event-panel|event-kind|event-btn|event-results|busy)"' web/index.html | sort -u
```
Expected: all 7 present exactly once each.

Then run the full baseline diff from Task 2 Step 3 again — by this point
every id from the original file must be present with none missing:
```
grep -oE 'id="[a-z0-9-]+"' web/index.html | sort -u > /tmp/ids-final.txt
diff /tmp/ids-before.txt /tmp/ids-final.txt
```
Expected: empty diff (identical id sets).

- [ ] **Step 5: Manual check**

Start `python app.py`, load page, load sample shift. Click "Manifest" tab —
confirm destination cards render (exercises `renderDests()` writing into
`#dest-list`, unchanged). Add/remove an order line on a destination card —
confirm existing delegated listeners on `#dest-list` still work (their
selectors like `data-remove-line` are untouched). Click Run (rail icon from
Task 4) — confirm `#busy` shows inside the Results tab, then after the API
call resolves confirm `renderPlan()` populates `#results` and the Results
tab shows the ladder/metrics/truck cards. Manually click into the "Events"
tab — confirm the disruption banner un-hides and trigger a disruption,
confirming `renderEvent()` still writes into `#event-results` correctly.

- [ ] **Step 6: Commit**

```bash
git add web/index.html
git commit -m "feat: replace stacked-scroll panels with tabbed side panel (Manifest/Results/Events)"
```

---

### Task 7: GSAP setup, reduced-motion wrapper, load-in reveal

**Files:**
- Modify: `web/index.html` — add GSAP CDN script tags after the Leaflet
  script tag, before the existing `<script>` block
- Modify: `web/index.html` — add GSAP init + matchMedia wrapper + load
  reveal at the very top of the existing `<script>` block (after the `const
  CITIES = {...}` and `TRUCK_COLORS` declarations, before `const S = {...}`)

**Interfaces:**
- Consumes: nothing (foundational)
- Produces: a global `mm` (the `gsap.matchMedia()` instance) and a global
  helper `animateIn(targets, vars)` — a thin wrapper around `gsap.from()`
  that no-ops (sets end-state instantly via `gsap.set()`) under
  `prefers-reduced-motion`. Consumed by Task 8's animation hooks in
  `renderPlan()`, `renderDests()`, `renderEvent()`.

- [ ] **Step 1: Add GSAP CDN tags**

Add immediately after the existing Leaflet `<script>` tag
(`web/index.html:589` in the original,
`<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" .../>`):

```html
<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js" integrity="sha512-7eHRwcbYkK4d9g/6tD/mhkf++eoTHwpNM9woBxtPUBWm67zeAfFC+HrdoE2GanKeocly/VxeLvIqwvCdk7qScg==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
```

GSAP core includes the Timeline API — no separate timeline plugin script
needed (per gsap-timeline skill: `gsap.timeline()` is part of gsap core).
Uses cdnjs (not unpkg) so the pinned SRI hash above is verifiable against
cdnjs's own published hash, matching the Leaflet tag's existing
integrity/crossorigin pattern.

- [ ] **Step 2: Add matchMedia wrapper and helper**

Add at the top of the existing `<script>` block, immediately after the
`const TRUCK_COLORS = [...]` line and before `const S = {...}`:

```javascript
/* Motion: reduced-motion-aware GSAP helper */
let REDUCE_MOTION = false;
const mm = gsap.matchMedia();
mm.add('(prefers-reduced-motion: reduce)', () => { REDUCE_MOTION = true; });
mm.add('(prefers-reduced-motion: no-preference)', () => { REDUCE_MOTION = false; });

function animateIn(targets, vars) {
  const els = typeof targets === 'string' ? document.querySelectorAll(targets) : targets;
  if (!els || (els.length !== undefined && els.length === 0)) return;
  if (REDUCE_MOTION) { gsap.set(els, { opacity: 1, y: 0, x: 0, scale: 1 }); return; }
  gsap.from(els, { duration: 0.5, ease: 'power2.out', ...vars });
}
```

- [ ] **Step 3: Add header/rail load-in reveal**

Add at the end of the `<script>` block's `start()` IIFE, right after
`initMap(); renderDests();` (the last line before the IIFE's closing):

```javascript
  animateIn('.brand, .kpi-strip .kpi, .status-pill', { opacity: 0, y: -8, stagger: 0.06 });
  animateIn('.rail-icon', { opacity: 0, x: -8, stagger: 0.05, delay: 0.1 });
```

This runs once, on initial page load, after the catalogue fetch resolves and
the map/dest-list are ready — motivated as "hierarchy on first paint" per
the spec.

- [ ] **Step 4: Grep-check script tag order**

```
grep -n 'unpkg.com\|cdnjs.cloudflare.com' web/index.html
```
Expected: Leaflet CSS `<link>` (unpkg), then later Leaflet JS `<script>`
(unpkg), then GSAP JS `<script>` (cdnjs), then the existing inline
`<script>` block — in that order (GSAP must load before the inline script
uses `gsap.matchMedia()`). Confirm the GSAP tag carries `integrity=` and
`crossorigin="anonymous"` attributes.

- [ ] **Step 5: Manual check**

Start `python app.py`, load page with DevTools console open. Confirm no
"gsap is not defined" error. Confirm header brand/KPIs and rail icons fade
in with a slight upward/leftward motion on load. In DevTools, enable
"Emulate CSS prefers-reduced-motion: reduce" (Rendering tab), reload —
confirm elements appear instantly with no animation (opacity 1 immediately,
no visible slide).

- [ ] **Step 6: Commit**

```bash
git add web/index.html
git commit -m "feat: add GSAP with reduced-motion-aware load-in reveal"
```

---

### Task 8: Motivated motion in render functions (results, map routes, events, busy state)

**Files:**
- Modify: `web/index.html` — insert animation hooks inside the existing
  `renderPlan(d)`, `renderDests()`, `renderEvent(d)`, `drawRoutes(trucks)`
  functions, plus the `$('plan-btn').onclick` handler and `$('icon-rail')`
  drawer click handler (from Task 4) and `.side-tabs` click handler (from
  Task 6) — all additive insertions, no existing logic removed.

**Interfaces:**
- Consumes: `animateIn()` and `REDUCE_MOTION` from Task 7,
  `openDrawer()`/`closeDrawer()` from Task 4, `switchTab()` from Task 6.
- Produces: nothing further downstream — this is the last functional task.

- [ ] **Step 1: KPI count-up + staggered truck/ladder reveal in `renderPlan()`**

In the existing `renderPlan(d)` function, the line `$('event-panel').hidden
= false;` currently sits right before `drawRoutes(d.trucks);` at the end of
the function. Insert the following immediately after `drawRoutes(d.trucks);`
(i.e. as the new last lines of `renderPlan`):

```javascript
  switchTab('results');
  animateIn('.ladder-container', { opacity: 0, y: 12 });
  animateIn('.metric-card', { opacity: 0, y: 10, stagger: 0.05, delay: 0.1 });
  animateIn('.truck-card', { opacity: 0, y: 16, stagger: 0.08, delay: 0.15 });
  animateIn('.rung', { opacity: 0, x: -10, stagger: 0.06, delay: 0.2 });

  if (!REDUCE_MOTION) {
    document.querySelectorAll('.metric-card value').forEach(el => {
      const text = el.textContent;
      const match = text.match(/-?[\d,]+\.?\d*/);
      if (!match) return;
      const target = parseFloat(match[0].replace(/,/g, ''));
      if (Number.isNaN(target)) return;
      const prefix = text.slice(0, match.index);
      const suffix = text.slice(match.index + match[0].length);
      const obj = { v: 0 };
      gsap.to(obj, {
        v: target, duration: 0.8, delay: 0.2, ease: 'power2.out',
        onUpdate: () => { el.textContent = prefix + Math.round(obj.v * 10) / 10 + suffix; }
      });
    });
  }
```

This auto-switches to the Results tab when a plan finishes (feedback: your
run just completed), staggers the ladder/metric/truck cards in (storytelling
of the solve), and animates KPI numbers counting up from 0 to their final
value (feedback: these are computed, not static) — all gated by
`REDUCE_MOTION` for the counter, and by `animateIn`'s own internal gate for
the stagger reveals.

- [ ] **Step 2: Staggered route fade-in in `drawRoutes()`**

The existing `drawRoutes(trucks)` function draws each truck's polyline via
`L.polyline(...).addTo(routeLayer)` inside a `trucks.forEach(t => {...})`
loop. Leaflet polylines are SVG paths in the DOM once added; after the
existing `trucks.forEach(...)` loop and the existing `if (pts.length)
map.fitBounds(...)` line, add:

```javascript
  if (!REDUCE_MOTION) {
    const paths = document.querySelectorAll('.leaflet-overlay-pane path');
    gsap.set(paths, { opacity: 0 });
    gsap.to(paths, { opacity: 1, duration: 0.4, stagger: 0.12, delay: 0.3, ease: 'power1.out' });
  }
```

This targets the SVG `<path>` elements Leaflet renders for each polyline,
staggered by truck index (they're appended to the DOM in the same order the
`forEach` runs), fading each route in — same "routes being solved"
storytelling as the truck-card stagger, applied to the map itself.

- [ ] **Step 3: Disruption banner slide-in and delta counters in `renderEvent()`**

The existing `renderEvent(d)` function sets `$('event-results').innerHTML =
...` first, then conditionally calls `renderPlan(d)` or `drawRoutes(d.trucks)`.
Insert immediately after the `$('event-results').innerHTML = ...` assignment
(before the `if (d.committed) {...}` block):

```javascript
  animateIn('#event-results > div', { opacity: 0, y: 10 });
  if (!REDUCE_MOTION) {
    document.querySelectorAll('#event-results small').forEach(el => {
      gsap.from(el, { opacity: 0, duration: 0.4, delay: 0.3 });
    });
  }
```

The delta `<small>` elements (rendered by the existing `delta(k, lower)`
helper inside `renderEvent`) fade in slightly after the main banner content,
drawing the eye to what changed (feedback: something changed as a direct
result of the disruption).

- [ ] **Step 4: Drawer slide animation**

Replace the `openDrawer`/`closeDrawer` functions added in Task 4 with GSAP-
driven versions (same signatures, same callers, no change to the click
handlers that call them):

```javascript
function openDrawer(name) {
  const drawer = $('config-drawer');
  const wasHidden = drawer.hidden;
  drawer.querySelectorAll('.drawer-section').forEach(s => {
    s.classList.toggle('active', s.dataset.section === name);
  });
  $('icon-rail').querySelectorAll('.rail-icon[data-drawer]').forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.drawer === name));
  });
  drawer.dataset.open = name;
  if (wasHidden) {
    drawer.hidden = false;
    if (REDUCE_MOTION) { gsap.set(drawer, { x: 0, opacity: 1 }); }
    else { gsap.fromTo(drawer, { x: -24, opacity: 0 }, { x: 0, opacity: 1, duration: 0.35, ease: 'power2.out' }); }
  }
  return wasHidden;
}
function closeDrawer() {
  const drawer = $('config-drawer');
  drawer.dataset.open = '';
  $('icon-rail').querySelectorAll('.rail-icon[data-drawer]').forEach(b => b.setAttribute('aria-pressed', 'false'));
  if (REDUCE_MOTION) { drawer.hidden = true; return; }
  gsap.to(drawer, { x: -24, opacity: 0, duration: 0.25, ease: 'power1.in', onComplete: () => { drawer.hidden = true; } });
}
```

- [ ] **Step 5: Tab cross-fade**

Replace the `switchTab` function added in Task 6 with:

```javascript
function switchTab(name) {
  document.querySelectorAll('.side-tab').forEach(t => t.setAttribute('aria-selected', String(t.dataset.tab === name)));
  const panes = document.querySelectorAll('.tab-pane');
  panes.forEach(p => {
    if (p.dataset.pane === name) {
      p.classList.add('active');
      if (!REDUCE_MOTION) gsap.fromTo(p, { opacity: 0 }, { opacity: 1, duration: 0.25 });
    } else {
      p.classList.remove('active');
    }
  });
}
```

- [ ] **Step 6: Busy-state pulse (already CSS-driven from Task 6)**

No JS change needed — the `.spinner-pulse` CSS `@keyframes pulse-ring`
added in Task 6 Step 1 runs via pure CSS animation, not GSAP, since it's a
simple infinite loop with no sequencing needs. Confirm the reduced-motion
media query gates it: add to Task 6's CSS block (append here since it's
motion-related):

```css
@media (prefers-reduced-motion: reduce) {
  .spinner-pulse { animation: none; opacity: 1; transform: scale(1); }
}
```

- [ ] **Step 7: Grep-check no existing function signatures changed**

```
grep -n 'function renderPlan\|function renderDests\|function renderEvent\|function drawRoutes\|function openDrawer\|function closeDrawer\|function switchTab' web/index.html
```
Expected: exactly one declaration each, same names/arities as before this
task (`renderPlan(d)`, `renderDests()`, `renderEvent(d)`, `drawRoutes(trucks)`
unchanged signatures; `openDrawer(name)`, `closeDrawer()`, `switchTab(name)`
same signatures as Task 4/6, only bodies changed).

- [ ] **Step 8: Manual check — full regression pass**

Start `python app.py`, load page, and walk the complete interaction list
from the spec's Testing section:
1. Load Sample Shift → destinations appear on map and in Manifest tab.
2. Add an order line to a destination → new line row appears with correct
   product/qty/priority defaults.
3. Remove an order line → row disappears; if it was the last line, the
   destination card disappears too (existing behavior).
4. Change a line's product/quantity/priority → totals in header KPIs update.
5. Toggle Objective Weighting and Annealing Precision segmented controls →
   `aria-pressed` state moves correctly, `S.policy`/`S.effort` update
   (verify via a temporary `console.log(S)` or by checking a subsequent plan
   request payload in DevTools Network tab).
6. Toggle Weather Data Feed to Manual → Peak Ambient Temp field un-hides.
7. Change Location & Ambient Profile → map recenters, depot pin moves.
8. Click Run → busy pulse shows in Results tab, view auto-switches to
   Results tab, and on completion: KPI values count up, ladder/metric/truck
   cards stagger in, map routes fade in staggered.
9. Switch to Events tab → disruption banner visible, trigger a disruption →
   banner content updates, delta values fade in, map/plan updates if
   `d.committed`.
10. Confirm dragging map / clicking to add a new destination pin still
    calls `addDestination` correctly (existing `map.on('click', ...)`
    handler, untouched).
11. Enable "prefers-reduced-motion: reduce" in DevTools → repeat steps 8-9,
    confirm all transitions are instant (no stagger, no slide, no count-up
    animation — values just appear at final state) and the busy pulse is
    static.

- [ ] **Step 9: Commit**

```bash
git add web/index.html
git commit -m "feat: add motivated GSAP motion to results, map routes, drawer, tabs, and disruption events"
```

---

### Task 9: Final structural diff and cleanup pass

**Files:**
- Modify: `web/index.html` (cleanup only, no new features)

**Interfaces:**
- Consumes: everything from Tasks 1-8
- Produces: final shipped file

- [ ] **Step 1: Full id-set regression check**

```
grep -oE 'id="[a-z0-9-]+"' web/index.html | sort -u > /tmp/ids-shipped.txt
diff /tmp/ids-before.txt /tmp/ids-shipped.txt
```
Expected: empty diff. If any id is missing, find which task's markup
dropped it and fix that task's HTML block before proceeding.

- [ ] **Step 2: Confirm no leftover references to deleted CSS classes**

The original file used `.stitch-card`, `.panel`, `.panel-header`,
`.panel-body`, `.rail` (old sidebar), `.work` (old main), `.app` (old grid
root), `.topbar` (old header). These were replaced by
`.config-drawer`/`.drawer-section`, `.console`, `.console-header`,
`.icon-rail`, `.map-hero`, `.side-panel` respectively across Tasks 2-6. Run:

```
grep -n 'class="stitch-card\|class="panel\|class="rail"\|class="work"\|class="app"\|class="topbar"' web/index.html
```
Expected: no matches. If any remain, they're dead markup from an
incomplete replacement in an earlier task — remove them.

- [ ] **Step 3: Manual full walkthrough**

Repeat Task 8 Step 8's full interaction list one more time end-to-end on a
fresh page load (not mid-session from prior tasks) to confirm the shipped
file works as a whole, not just incrementally.

- [ ] **Step 4: Final commit**

```bash
git add web/index.html
git commit -m "chore: verify no dead CSS classes remain after frost-hybrid redesign"
```

If Step 2 found nothing to remove, skip this commit (no changes to commit).
