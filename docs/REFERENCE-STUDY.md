# JobLedger — Phone-first Reference Study

Issue #32, step 1 of 3 (study → brief → build). Dated 2026-12-02. The design brief (`docs/DESIGN.md`) may only use rules that trace to a pattern ID (`P-n`) here or to a portfolio-ethos ID (`E-n`) below. The study is done before the brief; no redesign starts from outside it.

## 0. Method and honesty about sources

- **In-repo evidence (verified against the tree on 2026-12-02):** the current code (`src/app.ts`, `src/style.css`, `src/index.template.html`), `docs/SPEC.md` §4–§5 (UX review, U-1…U-5, A-1…A-6) and `BRIEF.md` (Haptics standard). Marked **[repo]**.
- **External guidance and category leaders: [recalled, not live-verified].** The session's web-search permission was denied, so nothing below was fetched this session. Patterns are stated at the level I am confident of (published platform guidance and long-stable product behavior), with the source to re-check. Numeric values are included only where they are stable published guidance. **Before the build starts, someone with web access should tick each `[recalled]` row against its source** (listed in §6). A pattern that fails the check is struck and any rule that traces only to it is struck with it.
- Competitor screenshots were not captured. No claim here depends on a competitor's pixel layout.

## 1. Portfolio ethos (the second allowed trace)

The issue names it: **Regimen-calm, glanceable, ease of use outranks core functionality.** Plus house rules already written in the repo.

| ID | Ethos rule | Source |
|---|---|---|
| E-1 | **Calm.** Nothing on screen competes with the information. No decoration that carries no information. | Issue #32 ("Regimen-calm"); problem list ("aurora… competes with the information") |
| E-2 | **Glanceable.** The home screen answers one question — what needs a nudge today — without scrolling or reading. | Issue #32 |
| E-3 | **Ease of use outranks core functionality.** When a feature and the frequent path conflict, the frequent path wins. | Issue #32 |
| E-4 | **Delight with a job.** Delight must do work (confirm, orient, reward a real habit); never decoration for its own sake. | Issue #32 (f) |
| E-5 | **Touch floor.** ≥44 px primary targets; text floor 12 px labels / 13 px hints in the phone target. | `docs/SPEC.md` U-1, U-3 (house standard from Daily Lift) [repo] |
| E-6 | **Protect accessibility.** Focus-visible, reduced motion, reduced transparency, ARIA roles, live-region toasts must not regress; TalkBack pass on board and job views. | `docs/SPEC.md` U-4 [repo] |
| E-7 | **Haptic vocabulary:** confirm-type on primary confirms, light tick on steppers, none on passive reading; haptics never the only signal. | `BRIEF.md` Haptics; `docs/SPEC.md` H-1…H-5 [repo] |
| E-8 | **House rules:** local-first, no accounts, one-time pricing; nothing subscription-shaped or Teal-clone-shaped. | `docs/SPEC.md` §3; `BRIEF.md` [repo] |

## 2. Current-state findings (what the study has to fix)

| ID | Finding | Evidence |
|---|---|---|
| F-1 | Five columns, `minmax(220px, 1fr)`, side-scroll; ~1.5 columns visible on the cover screen. A snap-scroll fallback at ≤560 px exists but still renders five 82vw columns. | `src/style.css:65,159-162`; SPEC §4, U-2 [repo] |
| F-2 | Drag is the primary move on desktop; on touch there is a `⇄` per-card menu (2 taps) but the menu is a floating popover over a long column. | `src/app.ts:113-127`, `data-move` [repo] |
| F-3 | Aurora: three blurred orbs (`.orbs`, `blur(70px)`) behind all content, plus `backdrop-filter` glass on cards/tabs. | `src/index.template.html:16`, `src/style.css:175-206` [repo] |
| F-4 | Stage counts rendered twice: the strip (`renderStrip`, `src/app.ts:103`) and every column `<h3>` (`boardResults`, `src/app.ts:133`); Pulse adds a third "Active"/"Follow-ups due" tile. | [repo] |
| F-5 | "What needs a nudge" lives in Pulse (second-to-last tab, `pulseView`) as a list under four stat tiles; home is the Board. Board card shows only a "Follow-up due" pill. | `src/app.ts:99-101, 308-334` [repo] |
| F-6 | Top tab bar (`Board / Job / Pulse / Data`), where "Job" is a detail view, not a destination. | `src/app.ts:99-102` [repo] |

## 3. Pattern catalogue

Each pattern: what it is, where it is seen, the rule it supports, and verification status.

### 3.1 Platform guidance (Android / Material)

| ID | Pattern | Seen in | Status |
|---|---|---|---|
| P-1 | **Bottom navigation on compact windows**: 3–5 top-level destinations, always visible, label + icon, current destination marked. Navigation rail on medium/expanded widths. | Material 3 navigation bar / rail guidance; Gmail, Google Calendar, Play Store | [recalled] — re-check m3.material.io "Navigation bar" |
| P-2 | **Primary touch target 48 dp** (Android accessibility guidance); iOS HIG 44 pt; WCAG 2.2 SC 2.5.8 sets a 24 px floor and 2.5.5 44 px as the enhanced target. The repo's own floor is 44 px. | Android accessibility docs, HIG, WCAG 2.2 | [recalled] — re-check developer.android.com/guide/topics/ui/accessibility/principles |
| P-3 | **Segmented control for switching among 2–5 mutually exclusive views of the same content**; selection state is explicit; labels short. | Material 3 segmented button guidance; iOS segmented control | [recalled] — re-check m3.material.io "Segmented buttons" |
| P-4 | **Window size classes**: compact (<600 dp), medium (600–839 dp), expanded (≥840 dp). Foldables: folded cover screen = compact; unfolded inner screen = medium/expanded. **List-detail** is the canonical two-pane layout for expanded. | Android large-screen / adaptive layout guidance | [recalled] — re-check developer.android.com/develop/ui/compose/layouts/adaptive/use-window-size-classes |
| P-5 | **Thumb zone**: frequent actions in the lower part of a one-handed phone screen; top of screen is for reading, not reaching. | Android & iOS ergonomics guidance; Hoober's one-handed mobile studies | [recalled] — direction is stable; no numeric rule is taken from it |
| P-6 | **Respect system settings**: reduce-motion, dark theme, font scale, haptics-off. | Android accessibility settings | [recalled]; local confirmation in `docs/SPEC.md` U-4, H-5 [repo] |
| P-7 | **Predictable back**: system back returns from detail to its list and keeps scroll/selection state. | Android navigation principles | [recalled] |

### 3.2 Category leaders (job-search trackers)

| ID | Pattern | Seen in | Status |
|---|---|---|---|
| P-8 | **Kanban by stage is the category's shared mental model** (Saved → Applied → Interview → Offer). Users arrive expecting stages; the model is right, the *rendering* on a phone is the problem. | Teal, Huntr, Simplify, Notion/Trello job templates | [recalled] — baseline also in `BRIEF.md` "Market baseline: Teal" [repo] |
| P-9 | **Reminders / follow-ups are a headline feature of the leaders** but are frequently a secondary tab or a per-job field; nudges delivered by notification/email. Gap: a glanceable, in-app answer. | Teal (reminders), Huntr (follow-up reminders) | [recalled] — re-check each product's mobile app |
| P-10 | **Account-required, cloud, subscription-gated** is the category default — JobLedger's differentiation is local-first and one-time; the design must not borrow that shape. | Teal pricing and sign-in | [recalled]; ethos E-8 [repo] |

### 3.3 "Today" and glanceability leaders (task and habit apps)

| ID | Pattern | Seen in | Status |
|---|---|---|---|
| P-11 | **A Today home**: the default screen is the list of what needs attention now, ordered overdue → due today, not the whole database. Everything else is a tap away. | Things 3 "Today", Todoist "Today", Google Tasks | [recalled] |
| P-12 | **Overdue is surfaced first and kept visually distinct but not alarming** (one accent, no red walls). | Todoist overdue section, Things | [recalled] |
| P-13 | **One-tap resolve on the row**: the item's most frequent action (complete / snooze) is a button on the row itself, so the common case never opens the item. | Todoist and Things checkboxes, Gmail inline actions, `docs/SPEC.md` A-6 (Contacted today / +1 week on cards) | [recalled]; [repo] for A-6 |
| P-14 | **Single source for a count**: a number is shown once, at the control that owns it (badge on the nav item, count in a filter chip), not repeated in headers and tiles. | Gmail inbox/labels, Material badges | [recalled] |

### 3.4 Delight with a job (wow)

| ID | Pattern | Seen in | Status |
|---|---|---|---|
| P-15 | **Completion feedback that confirms and rewards the commit**: a short, physical animation (check fill, card settling, subtle confetti or glow) paired with a haptic, on a *deliberate* commit only. Duration short, skippable by reduce-motion. | Things 3 check-off, Todoist completion, Duolingo lesson complete | [recalled] |
| P-16 | **Streak / momentum visual that reflects a real habit and is forgiving**: shows consecutive periods of the habit, not guilt; the unit matches the real cadence (for job search, a *week*, not a day, since applying daily is not realistic). | Duolingo streak, Apple Fitness rings, `docs/SPEC.md` Pulse "Applications per week" bars [repo] | [recalled]; [repo] for data source |
| P-17 | **Empty states that say what to do next and feel intentional**: one illustration or glyph, one sentence, one primary action; "all clear" states are celebratory, first-run states are inviting. | Material empty-state guidance, Things "Today" empty (evening) state, Todoist "all done" | [recalled]; local baseline in `docs/SPEC.md` §4 ("Empty and error states") [repo] |

## 4. Pattern → implication matrix

What each pattern implies for JobLedger specifically.

| Pattern | Implication |
|---|---|
| P-1, P-5, F-6 | Replace the top tab strip with a bottom navigation bar of real destinations only; remove "Job" as a tab. |
| P-3, P-8, F-1 | Keep the five-stage model; show *one stage* under a five-segment control (labels short: Saved, Applied, Screen, Interview, Offer). |
| P-13, F-2, SPEC A-2/A-6 | Move stage by tap on the card row/job view; no drag as primary; per-card quick actions. |
| P-11, P-12, F-5, E-2 | Home = Today: nudges first. |
| P-14, F-4 | One owner per count; remove column-header and duplicate Pulse counts. |
| E-1, F-3 | Flat calm background; remove orbs and glass. |
| P-4 | Folded = phone rules; unfolded = two stages side by side (or list-detail). |
| P-15, P-16, P-17 | Candidate wow moments (brief §3). |

## 5. Open study questions (not answered here)

1. **Swipe between stages**: the issue allows swipe or segmented. Swipe competes with Android system back gesture and horizontal edge gestures [recalled; unverified]; the brief therefore makes the segmented control authoritative and swipe an accelerator inside the content area. Needs a device pass on the Pixel 8a.
2. **Five segments at 360 dp**: ~65 dp per segment; "Interview" at 12 sp fits only barely. Needs an on-device check, with fallback: scrollable chip row (P-3 allows ≤5; chips are the fallback, not a new rule).

## 6. Sources to tick before build (all `[recalled]` rows)

- Material 3: Navigation bar; Navigation rail; Segmented buttons; Badges; Empty states — m3.material.io
- Android: accessibility principles (touch target size); window size classes; canonical layouts (list-detail); predictable back; large-screen / foldable quality tiers — developer.android.com
- WCAG 2.2 SC 2.5.5 and 2.5.8 — w3.org
- Apple HIG: Layout, Segmented controls — developer.apple.com
- Product observation (capture screenshots at the time): Teal, Huntr, Simplify mobile; Things 3 Today; Todoist Today; Duolingo streak; Apple Fitness rings
