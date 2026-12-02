# JobLedger — Phone-First Design Brief and UI Checklist

Issue #32, step 2 of 3. Written 2026-12-02. Every rule cites `docs/REFERENCE-STUDY.md` (R-n) or the portfolio ethos (E-n, defined there). A rule with no trace does not belong here. Builders read this before any UI work; the review grades UI PRs against section 7.

Design target: **phone portrait**. Folded Fold follows the same rules. Unfolded may show two stages side by side (R-15).
Implementation ships in the build after the Capacitor vc001 wrap of the current UI. This document changes no code.

## 1. What is wrong today (from the code)

| Finding | Where | Rule that fixes it |
|---|---|---|
| Five 220 px columns scroll sideways. | `board()` / `boardResults()` in `src/app.ts`, `.board` in `src/style.css` | R-1, R-2 |
| Drag is the primary move on non-touch; touch gets a small ⇄ menu. | `card()` | R-3 |
| Aurora orbs and a gradient sit behind content. | `.orbs` in `src/index.template.html`, `src/style.css:43,176-181` | R-8 |
| Stage counts appear in the strip, in every column header, and as Pulse tiles. | `renderStrip()`, `boardResults()`, `pulseView()` | R-7 |
| Due follow-ups live on Pulse, a secondary tab. Home is the board. | `pulseView()`, `renderTabs()` | R-6 |
| Top tabs, with "Job" as a tab that is empty until a job is picked. | `renderTabs()` | R-5 |
| Primary chrome text drops to 10.5 px at 560 px and below. | `src/style.css:142` | R-14 |

## 2. Navigation (R-5)

Bottom navigation bar, four labeled destinations, icon plus label, active one clearly marked:

1. **Today** (home, opens here)
2. **Board**
3. **Pulse**
4. **Data**

"Job" stops being a tab. A job opens as a full screen pushed over the current destination, with a back control; the bar stays visible. Add job is a single floating action button on Today and Board, reachable by thumb (R-17). Unfolded/expanded widths swap the bar for a rail (R-5, R-15).

## 3. Screens

### 3.1 Today (home) — R-6, R-7, R-9, R-10, E-2

Headline first, one line, the one number on screen: "**3 need a nudge today**" or, when none, the all-clear in 3.1.3.

1. **Needs a nudge** (overdue, then due today): one card per job. Card order: company and role, then the **next action with its date** ("Follow up with Dana, due yesterday"), then stage and days-here as small secondary text (R-9). Each card has two thumb actions: **Open** and **Done** (clears the nudge: logs contact and sets no new date, or sets +1 week, matching the existing "Contacted today" and "+1 week" actions).
2. **Coming up**: interviews in the next two weeks, soonest first, with Add to calendar.
3. **Everything else** is not shown. No stage counts, no charts on Today (R-7).

**Empty / all-clear:** one mark, one sentence ("Nothing is waiting. Nice."), one action (Add job, or Open Board) (R-10).

### 3.2 Board — R-1, R-2, R-3, R-4, R-7, R-14

- **Stage selector**: one segmented control across the top with the five stage names and **the only place stage counts appear** (R-7). Selecting a segment shows that stage's jobs as a single full-width list. Swipe left/right switches stage as a secondary path (R-2). Labels at least 12 px; if five names do not fit, they abbreviate with the full name as the accessible label, never shrink below the floor (R-14).
- **Stage columns, per-column headers and the Pulse "Active" tile no longer repeat the numbers.** One source: a derived `stageCounts` computed once and read by the selector (R-7).
- **Card**: company and role, next action and date (R-9), days-here secondary. A **Move chip** at the card's trailing edge is at least 44 px (R-14).
- **Move (R-3)**: tap the chip, a bottom sheet lists the five stages with the current one marked, tap a stage. No drag on touch. The move confirms with a **snackbar "Moved to Interview. Undo"** (R-4), light haptic tick (R-16).
- **Closed jobs**: a collapsed "Closed (n)" row at the bottom of the list, as today.
- **Search**: a search icon in the top bar that expands to a field; results replace the list, with the existing "N match, Clear" line.
- **Unfolded (expanded width)**: two adjacent stages side by side, the selector highlighting both (R-15). Drag may be offered here for pointer input only, always with the same Move chip as the non-gesture path (R-3, S-7).

**Empty states:** a stage with no jobs shows one mark, one line ("Nothing in Interview yet."), and Add job on Applied (R-10).

### 3.3 Job — R-6, R-9, R-14, R-16

Full screen over the current destination. Top: company, role, a stage control as a stepper (one light tick per step, R-16). Directly under it, a **Next action** block: the follow-up date, "+1 week", Contacted today, Draft email. The panels that exist today (match, history and notes, interviews, prep, people) follow as collapsible sections in this order: Next action, Match, Interviews, People, Prep, History and notes. Collapsed by default except Next action, so the screen opens glanceable (E-2). Delete lives under an overflow menu with its two-step confirm (E-3, E-4).

### 3.4 Pulse — R-7, R-12

The four tiles stay, with the **Active count removed** (it duplicates the stage selector, R-7). Follow-ups due is also removed: it is the Today headline (R-7). Remaining: Heard back, Days to a reply, then the weekly chart, "how far applications get", and sources.

### 3.5 Data

Content unchanged; the screen moves under the bottom bar and its text meets R-14. Restore keeps its two-step confirm.

## 4. Visual system — R-8, E-1

- Flat calm background: a single solid surface color per theme (light and dark). **Remove `.orbs` and both body gradients.** No gradient behind content anywhere.
- Color means something: stage color on the selector and chips, amber for due, nothing else is colored for decoration.
- Type floors: labels 12 px, hints 13 px, body 15 px; touch targets 44 px (R-14).
- Motion short and explanatory; with `prefers-reduced-motion`, state changes are instant (R-13).
- Keep: focus-visible outlines, ARIA tablist and roles (the selector is a `tablist`; the bottom bar is a `nav` with `aria-current`), live-region toasts (R-18).

## 5. Wow moments (acceptance criterion f)

Each delights with a job and each traces to a reference pattern.

**W-1 The move lands.** *Traces to R-11, R-4, R-13 (S-12 Things check, S-8, S-9).* When a job moves to a new stage, the card slides out of the current list toward the destination segment, the selector count for that stage ticks up with a short pulse, and the snackbar offers Undo. It answers "where did it go?" and makes progress felt. With reduced motion: the card is removed and the count updates with no animation.

**W-2 A nudge cleared.** *Traces to R-11, R-6 (S-12, S-13).* Tapping Done on a Today card draws a quick check, the card collapses, and the headline count drops ("2 need a nudge today"). Clearing the last one swaps the headline to the all-clear, which is the payoff of the glanceable home.

**W-3 Weekly rhythm in Pulse.** *Traces to R-12 (S-14), E-1.* A row of the last eight weeks, each filled if you made at least one application or follow-up that week, with this week's dot gently outlined until it is filled. A missed week is an empty ring, never red and never reset to zero with a message. It shows momentum without guilt.

**W-4 The all-clear empty state.** *Traces to R-10 (S-11, S-12).* A single calm mark, "Nothing is waiting. Nice.", and one action. Specified under 3.1 so it is built as part of Today, not added later.

## 6. Haptics (R-16, E-4)

Binding from `BRIEF.md`: confirm-type on add job, contacted today, saving a follow-up, closing and deleting, adding interviews and prep items, restore, and entering Pro; **light tick** on the stage stepper, the per-card Move, and "+1 week". **None** on Today reading, the selector as read, Pulse, tab switching, scrolling and search typing. The Done button on Today is a primary confirm (contacted today), so it uses confirm-type.

## 7. UI PR checklist and wow bar

A UI PR passes only if every item is checked and the PR states which.

- [ ] Phone portrait, 360 px wide: no horizontal scroll on Today, Board, Job or Pulse.
- [ ] One stage visible at a time on a compact width; selector switches stages; stage moves by tap (R-1, R-2, R-3).
- [ ] No drag-only action; every gesture has a visible tap alternative (R-3, R-2).
- [ ] No decorative gradient, orb or blur behind content (R-8).
- [ ] Each count appears once, from one source (R-7).
- [ ] Today shows the nudge headline and the next action first (R-6, R-9).
- [ ] Bottom navigation with 3 to 5 labeled destinations on compact widths (R-5).
- [ ] Touch targets 44 px or more; labels 12 px or more; hints 13 px or more (R-14).
- [ ] Reversible actions use a snackbar with Undo, not a dialog (R-4).
- [ ] Reduced-motion respected; focus-visible, roles, `aria-pressed`/`aria-current` and live regions intact (R-13, R-18).
- [ ] Haptics match section 6 (R-16).
- [ ] Empty state is one mark, one sentence, one action (R-10).
- [ ] Folded and unfolded checked on the Fold; unfolded may show two stages (R-15). Jason's Fold verdict is final.
- [ ] **Wow bar:** the PR states which of W-1..W-4 it delivers or touches, and the moment is delightful with a job, not decoration.
- [ ] Every new design rule in the PR traces to the study or the ethos; none invented.

**UI/UX check record.** Design brief verified against REFERENCE-STUDY.md and the ethos on 2026-12-02: every rule in sections 2 to 6 carries a trace (see the R-n/E-n cites inline). Coverage of the issue's acceptance criteria:

| Criterion | Where |
|---|---|
| (a) single-column board, tap moves | 3.2, R-1/R-2/R-3 |
| (b) follow-ups first | 3.1, R-6 |
| (c) calm background | 4, R-8 |
| (d) no duplicate counts | 3.2, 3.4, R-7 |
| (e) bottom navigation | 2, R-5 |
| (f) two or more wow moments | 5 (W-1 to W-4) |
| (g) traces | inline cites throughout |

## 8. Open items for Jason (not blocking)

- **DECISION-NEEDED:** Is "Today" the right name for the home destination? (Recommend "Today"; "Nudges" is the alternative.)
- **Pickup check:** confirm the Medium-confidence sources in the study on a real install (study, "Method and honesty note").
