# Coldline Quantum frontend redesign

Date: 2026-07-30
Scope: `web/index.html` only. No backend/API changes.

## Problem

Current UI (stacked panels: config rail on left, map/manifest/results stacked
in a single scrolling column) reads as generic "AI dashboard" template. User
wants a distinct professional layout, a real visual identity, and motivated
motion, not a coat of paint on the same structure.

## Design direction

**Theme: Frost hybrid.** Off-black graphite base (`#0A0C10`, not navy, not
pure black), frosted-glass panels (`backdrop-filter: blur` + 1px inner
highlight border, solid-fill fallback under `prefers-reduced-transparency`),
single ice-cyan accent (`#7DD8E8`) used only for primary actions, focus
states, and the "live" status indicator. Functional colors (rose = late/error,
amber = warn, emerald = quality/on-time/success) are data semantics, not
brand accent, and stay as-is. One radius scale: 12px soft on cards/panels,
pill only on segmented controls, tabs, and the primary CTA. Hairline solid
borders (not the old dashed "stitch" borders) with soft cold-toned shadows;
no neon glow spam.

Typography unchanged: Plus Jakarta Sans (UI) + JetBrains Mono (numbers).
Already loaded, not Inter, already matches dashboard convention of mono for
data. No font swap.

**Layout: map-hero command console**, replacing the stacked-panel scroll.
Confirmed via Figma mockup at
`https://www.figma.com/design/LQ0idIHyH0MFxvoXPp7GAw`.

```
+----------------------------------------------------------------+
| [mark] Coldline Quantum   LINES 12  PALLETS 340  VALUE $18.2k  * Live |
+----+-------------------------------------------+-----------------+
| S  |                                           | Manifest Results Events
| T  |                                           | ----------------------
| R  |         MAP  (hero, dominant, sticky)      |  tab content area
| P  |                                           |  scrolls independently
|    |                                           |  of the map
+----+-------------------------------------------+-----------------+
icon rail        big map, ~65% width               right panel, 380px fixed
```

- **Header** (64px): brand mark + wordmark, inline KPI strip (lines, pallets,
  cargo value — same data as today's `#s-lines`/`#s-pallets`/`#s-value`,
  restyled inline instead of separate stat pills), live status pill.
- **Icon rail** (64px fixed, far left): collapses today's three config
  "stitch-cards" (Depot & Environment, Reefer Fleet, QUBO Policy) behind four
  icon buttons — Settings, Fleet, Policy, Run. Clicking one opens a drawer
  that slides out over the map with that section's fields (reuses existing
  inputs/selects/ids verbatim, just re-parented into a drawer instead of
  always-visible stacked cards). Keeps config accessible without permanently
  eating horizontal space from the map.
- **Map hero** (fills remaining center width, full height): same Leaflet map,
  same tile layer, same pins/routes/click-to-add — just given the dominant
  visual role instead of a capped 400px panel.
- **Right panel** (380px fixed width): tabbed — **Manifest** (destination/
  cargo list, today's `#dest-list`), **Results** (KPI grid + temperature
  ladder + truck cards, today's `#results`), **Events** (disruption
  simulator, today's `#event-panel`). Tabs replace "scroll past everything to
  find results" with direct access; only one tab's content mounted/visible at
  a time, panel scrolls independently of the map.

Mobile/narrow fallback: icon rail + drawer collapses to a bottom sheet
trigger; right panel drops below the map as a full-width stacked section
(same as current mobile behavior, just simplified since there's no more
config rail width to reclaim).

## Functional contract (hard constraint)

Zero changes to: element IDs, the `S` state object, `api()` calls, event
listener wiring (`$('plan-btn').onclick`, `$('dest-list')` delegated
listeners, etc.), or request/response shapes. The redesign re-parents
existing elements into the new layout regions (drawer, tabs) and restyles
them; it does not rewrite the data flow. Where an element moves into a
drawer or tab, its `id` and behavior are preserved so existing JS keeps
working unmodified except for:
- new drawer open/close toggle logic (icon rail buttons)
- new tab switch logic (Manifest/Results/Events)
- new GSAP animation hooks added additively inside `renderPlan()`,
  `renderDests()`, `renderEvent()` right after their existing `innerHTML`
  writes

## Motion (GSAP core + timeline via CDN)

Every animation motivated; nothing decorative.

| Trigger | Animation | Why |
|---|---|---|
| Page load | Staggered reveal of rail icons, header KPIs | Hierarchy on first paint |
| Drawer open/close | Slide + fade timeline | Feedback: config panel state change |
| Tab switch | Cross-fade content, active tab underline slide | State transition |
| Plan result renders | Timeline-staggered truck cards + ladder rungs; KPI values count up from 0 | Storytelling (routes being solved) + feedback (values are computed, not static) |
| Map routes drawn | Per-truck route fade-in staggered by truck index | Same solve-in-progress storytelling as above |
| Disruption event | Banner slide-in, delta counters animate | Feedback: something changed |
| Busy/annealing state | Small pulse indicator (domain-relevant replacement for generic spinner) | Feedback during async solve |
| Button/card hover-press | Plain CSS transition (`transform`/`opacity` only) | No library needed for a hover state |

All GSAP animations wrapped in `gsap.matchMedia()` keyed to
`prefers-reduced-motion`; reduced-motion branch sets `duration: 0` /
skips stagger. Animated properties limited to `transform` and `opacity`
(GPU-cheap, no layout thrash).

## Testing

No test suite covers `web/index.html` (it's a static asset served by
`app.py`). Verification is manual: run `python app.py`, exercise load
sample → plan → disruption flow, confirm all existing interactions
(add/remove destination, add/remove line, change product/qty/priority,
policy/effort segmented controls, weather mode toggle, solver select)
still work identically, confirm drawer/tab/motion additions render
correctly, confirm `prefers-reduced-motion` collapses animation to static.

## Out of scope

- Any change to `app.py`, `src/`, `optimize/`, `predict/decay.py`, or API
  contracts.
- Any new dependency beyond GSAP (loaded via existing CDN pattern already
  used for Leaflet).
- Re-theming functional/semantic colors (rose/amber/emerald) or the
  temperature-band color scale.
