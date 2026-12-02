# JobLedger — Design (phone-first)

Canonical design entry point. Issue #32, step 2 of 3. Dated 2026-12-02. Every rule carries `Traces:` to a pattern in `docs/REFERENCE-STUDY.md` (`P-n`, `F-n`) or a portfolio-ethos rule (`E-n`, defined there in §1). A rule without a trace is invalid and must be removed, not defended. Implementation ships as the build after the Capacitor vc001 wrap of the current UI.

**Status of the traces:** `P-` rows marked `[recalled]` in the study were not live-verified (web access was denied this session). Tick them before build; a struck pattern strikes its rules.

**Design target:** phone portrait (compact width, ~360–412 dp). Fold: folded cover screen follows the phone rules exactly; unfolded may show two stages side by side (§4.7).

## 1. Visual style

- **D-1 Flat calm background.** One solid `--bg` behind all content, light and dark. The `.orbs` element and its CSS are removed; `backdrop-filter` glass is removed from cards, nav and chips (cards use solid `--panel` with the existing 1 px `--line` border). Traces: E-1, F-3; satisfies AC (c).
- **D-2 One accent, stage colors only as small markers.** `--accent` for the primary action and selected state; the five `--st0…4` colors appear only as a 8 px dot or 3 px edge marker, never as fills behind text. Status pills (`warn`, `good`) stay as today. Traces: E-1 (nothing competes with information), existing tokens in `src/style.css:1-30`.
- **D-3 Type and spacing floor.** Labels ≥12 px, hints ≥13 px, body ≥15 px; 16 px screen gutters; card gap 8 px. Respect system font scale. Traces: E-5, P-6.
- **D-4 Elevation is minimal.** Cards use border + the existing light `--shadow`; no layered glow. Traces: E-1.
- **D-5 Dark and light both first-class; reduced-motion honored for every animation in §3.** Traces: E-6, P-6.

## 2. UX quality bar

- **D-6 Primary targets ≥44 px**; the nav items, segments, card quick actions and form buttons. Spacing between adjacent targets ≥8 px. Traces: E-5, P-2.
- **D-7 Bottom navigation, four destinations: Today, Board, Pulse, Data.** Label + icon, selected item marked by color *and* a pill indicator (never color alone). "Job" is not a destination; it is a detail screen pushed over Board/Today with back returning to where the user came from. Traces: P-1, P-7, P-5, F-6, E-3; satisfies AC (e).
- **D-8 One owner per count.**
  - Stage counts live only on the stage switcher segments (one number per segment).
  - The follow-up count lives only in the Today headline and as the badge on the Today nav item (same `dueNudges()` value; nothing else renders it).
  - Board column headers, the top stat strip and the Pulse "Follow-ups due" and "Active" tiles are removed. Pulse's "How far applications get" is a *different measure* (ever reached a stage) and stays, titled so it cannot be read as current counts.
  - Counts are computed by one function each (`stageCounts()`, `dueNudges()`), and a test asserts the rendered numbers equal them. Traces: P-14, F-4, E-1; satisfies AC (d).
- **D-9 Moves are taps.** Moving a job to another stage = at most two taps from the board card: tap the stage chip on the card → pick stage in a bottom sheet (large rows, current stage marked, ≥48 px). From job view, the existing stage track stays (one tap). Drag-and-drop is removed from the phone build and remains desktop-only, secondary. Traces: P-13, P-2, F-2, `docs/SPEC.md` A-2 (≤2 taps requirement, Req. 9); satisfies AC (a).
- **D-10 Primary actions at the bottom.** "Add job" is a bottom-anchored button (above the nav) on Today and Board, not a top-bar button. Traces: P-5, E-3.
- **D-11 Row-level quick actions on nudges.** Each nudge row carries *Contacted today* and *+1 week* directly on the row; opening the job is secondary. Traces: P-13, `docs/SPEC.md` A-6, E-3.
- **D-12 Sheets and forms.** Add job opens as a dedicated full-screen sheet (not inline above the board), Company and Title required, paste-from-clipboard on the posting field. Traces: `docs/SPEC.md` §4 "Add an application", A-4, F-1, E-3.
- **D-13 System back is predictable:** closes sheet → job → returns to the originating destination with scroll position and selected stage kept. Traces: P-7.
- **D-14 Accessibility parity.** TalkBack announces stage segments as a tab group with selected state and count ("Applied, 4 jobs, selected"); live-region toast for every move; focus returns to the moved card's new position. Haptics follow `BRIEF.md` (confirm on committed moves; tick on stage step; none on reading surfaces) and are never the only signal. Traces: E-6, E-7, P-6.

## 3. Wow criteria

Three named moments; each earns its place by doing a job (E-4). Each is skipped under reduced-motion, leaving the state change itself (§3 "reduced-motion form").

- **W-1 The stage-move settle (confirms the commit).** On a deliberate stage move, the card leaves the current list with a short slide-and-fade (≤250 ms), the destination segment's count ticks up with a brief highlight, and a confirm haptic fires. A move *into Offer* gets a one-time slightly richer version (accent glow on the Offer segment, ≤600 ms). The job it does: proves the tap registered and tells the user *where the job went* without making them hunt. Traces: P-15, E-4, E-7, P-6. Reduced-motion form: instant move + toast "Moved to Interview" (live region).
- **W-2 Weekly momentum in Pulse (rewards a real habit).** A weekly-streak ring at the top of Pulse: consecutive weeks with at least one application or follow-up completed, plus this week's progress toward a user-set weekly target (default 5 applications, stored locally). A missed week resets gently: copy never scolds, and the previous best is kept. The unit is a week because daily cadence is unrealistic for job searches. Data comes from the existing `weekly_applied` series (`pulseView()`). The job it does: turns an invisible, discouraging long process into a visible, forgiving rhythm. Traces: P-16, E-4, F-4 (single count owner: the ring reads `weekly_applied`, it does not add a new count), E-1 (one ring, no leaderboard). Reduced-motion form: static ring.
- **W-3 The all-clear empty state (celebrates "nothing is waiting").** When Today has no nudges, the headline becomes a calm full-bleed "All clear" with one glyph, one sentence naming the next scheduled thing ("Next: interview with Acme, Thu 2 pm" or "Nothing scheduled") and one primary action (Add job / Save a posting). First-run empty (no jobs) is the inviting variant: one sentence, "Start with sample jobs" and "Add your first job" (`docs/SPEC.md` A-5). The job it does: turns the zero-state into the rewarding end of the daily loop and tells the user what happens next. Traces: P-17, P-11, E-2, E-4, `docs/SPEC.md` §4 empty states.

Wow bar for any future UI: it must name its job, trace to a pattern, respect reduced-motion and E-1, and never delay the frequent path (E-3).

## 4. Screens and flows

### 4.1 Today (home, new)
Order, top to bottom (Traces: P-11, P-12, E-2; satisfies AC (b)):
1. Headline: "**3 need a nudge today**" (the single owner of the count, D-8) or the all-clear state (W-3).
2. Nudge list: overdue first, then due today; each row = company, role, reason ("follow-up set for Mon" / "8 days quiet"), stage dot; row quick actions (D-11). One accent for overdue; no red blocks (P-12).
3. "Coming up": interviews in the next 7 days, with calendar link (existing data, `upcoming_interviews`).
4. Bottom: Add job (D-10).

Nothing else on this screen. No stat tiles, no charts.

### 4.2 Board (single stage)
- Header: search icon (expands to field), no title text duplication.
- **Stage switcher:** five-segment control, labels Saved / Applied / Screen / Interview / Offer, each segment showing its count (D-8). Segments ≥44 px tall. Fallback if labels do not fit on a 360 dp device: a horizontally scrollable chip row with the same content (study §5.2). Traces: P-3, P-8, F-1; satisfies AC (a).
- **Content area:** the selected stage's cards only, single column, full width. Horizontal swipe inside the content area is an *accelerator* for adjacent stage switching; the segmented control is authoritative (system back/edge gestures must keep working). Traces: P-3, P-1 (study §5.1).
- **Card:** company, role, days in stage, one pill (next interview or follow-up due), and a stage chip that opens the move sheet (D-9). No drag handle on phone.
- Closed jobs: the existing show/hide toggle stays at the foot of the list; closed jobs never appear in segment counts. Traces: `docs/SPEC.md` §4 "Closed jobs are handled well".
- Empty stage: one sentence + the stage's natural next action. Traces: P-17.

### 4.3 Job view (pushed detail)
- Back arrow returns to origin (D-13). Stage track retained as the one-tap stepper (E-7 tick per step). Follow-up controls, People, Interviews, Prep, Match unchanged in function; panels become a vertical list of full-width cards. Traces: E-3 (do not remove function), P-7.

### 4.4 Pulse
- Top: W-2 momentum ring. Then Applications per week, How far applications get, Where applications came from (existing panels, one column). Stat-tile row removed (D-8). Passive reading surface: no haptics (E-7).

### 4.5 Data
- Existing panels in one column; no change of function. Play-build hiding rules (sync, API key) unchanged (`docs/SPEC.md` §6 Req. 1).

### 4.6 Add job sheet — see D-12.

### 4.7 Fold, unfolded (medium/expanded width)
- Folded = §4.1–4.6 unchanged. Unfolded (width ≥600 dp): Board shows **two adjacent stages side by side** (selected stage + next); bottom nav becomes a navigation rail on the left. Job view opens as the right-hand pane (list-detail) rather than pushing. Traces: P-4, P-1, issue #32 design target. Verified by Jason on his Fold (SPEC/CLAUDE test-device rule).

## 5. Off-limits

- No decorative gradient, orb, blur or animated background behind content (D-1).
- No drag as the only way to do anything on touch (D-9).
- No second place that renders a count already owned (D-8).
- No red full-width alert blocks or guilt copy (streak resets, overdue) (P-12, P-16, E-1).
- No haptics on passive reading surfaces (E-7).
- No account, cloud or subscription-shaped features (E-8, P-10).
- No new design rule without a `Traces:` line; new decisions are added to this file, not to new loose files.
- No animation that delays or blocks the frequent path (E-3, P-6).

## 6. Supporting docs

- `docs/REFERENCE-STUDY.md` — the reference study and trace IDs.
- `docs/SPEC.md` — UX review (§4), UI improvements U-1…U-5, requirements §6 (touch pipeline Req. 9, phone board Req. 12), Haptics H-1…H-5.
- `BRIEF.md` — product brief, market baseline, Haptics standard.
- `src/style.css`, `src/app.ts` — current implementation to be replaced per §7.
- `docs/screenshots/`, `docs/*.png` — current-state screenshots (pre-redesign).

## 7. Build plan (for the implementation item)

Order, each independently shippable: (1) D-1 flat background + glass removal; (2) `stageCounts()` / `dueNudges()` single sources and removal of duplicate counts (D-8) with tests; (3) Today screen + bottom nav (D-7); (4) single-stage board + segmented switcher + move sheet (D-9); (5) Add sheet (D-12); (6) W-1, W-3, then W-2; (7) unfolded layout (4.7). Phone-gate everything at ≤599 dp so desktop/server UI stays untouched until the unfolded step.

## UI PR checklist

A UI PR must pass every item, stating which it checked.

- [ ] Background is flat `--bg`; no orbs, gradients or blur behind content (D-1).
- [ ] Every number rendered on screen has exactly one owner function; no count appears twice on one screen (D-8).
- [ ] Today shows the nudge headline and list before anything else (4.1).
- [ ] Board shows one stage at a time with a segmented switcher; stage moves work by tap in ≤2 taps; no drag required (D-9, 4.2).
- [ ] Bottom navigation with four destinations on compact widths (D-7).
- [ ] Primary targets ≥44 px, labels ≥12 px, hints ≥13 px (D-3, D-6).
- [ ] Reduced-motion, dark/light, font-scale, TalkBack announce check done (D-5, D-14).
- [ ] Haptics per `BRIEF.md` vocabulary; none on reading surfaces (D-14).
- [ ] Wow moments used are named W-n, do a job, and have a reduced-motion form (§3).
- [ ] Every new rule or visual decision in the PR cites a `Traces:` ID and is added to this file.
- [ ] Verified on Pixel 8a (portrait) and, for §4.7, by Jason on the Fold.
- [ ] UI/UX check against this file recorded with its date in the PR description.

## Traceability to issue #32 acceptance criteria

| Criterion | Where met |
|---|---|
| (a) Single-column, one stage, segmented/swipe switching, tap moves | D-9, §4.2 |
| (b) Follow-ups first on home | §4.1, D-11 |
| (c) Calm background | D-1, §5 |
| (d) No duplicated counts | D-8 |
| (e) Bottom navigation | D-7 |
| (f) ≥2 named wow moments traced to study | W-1 (P-15), W-2 (P-16), W-3 (P-17) |
| (g) Every rule traces; no invented rules | `Traces:` on every rule; §5 forbids untraced rules |
