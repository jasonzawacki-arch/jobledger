# JobLedger — Phone-First Reference Study

Issue #32, step 1 of 3. Written 2026-12-02. The design brief (`docs/DESIGN.md`) may only cite rules from this file or from the portfolio ethos below. No redesign work starts from anything else.

## Method and honesty note

- **Provenance.** This session's live web search was denied, so nothing here was fetched today. Every source entry below is written from working knowledge of the product or guideline and carries a confidence tag: **High** (stable, widely documented behavior) or **Medium** (product behavior that changes between releases).
- **Pickup check (not a blocker).** Before the build starts, spend 30 minutes confirming the Medium entries on a real install (Huntr, Teal, Simplify, Trello). A pattern rule whose source no longer behaves that way gets edited here first, then in the brief.
- **Scope.** Category leaders (job trackers), the closest structural analogue (Trello-style boards on a phone), platform guidance (Material 3, Android large-screen/foldable), and two "today" surfaces that solved the glanceable-headline problem (Things 3 Today, Todoist Today).

## Portfolio ethos (the second allowed trace source)

| ID | Ethos | Source |
|---|---|---|
| E-1 | **Calm.** Regimen-calm: quiet surfaces, no decoration competing with information. | Portfolio design standard (Jason) |
| E-2 | **Glanceable.** The first screen answers the one question that matters without a tap. | Portfolio design standard (Jason) |
| E-3 | **Ease of use outranks core functionality.** If a feature costs ease, the feature yields. | Portfolio design standard (Jason) |
| E-4 | **Haptics vocabulary.** Confirm-type on primary confirms, light ticks on steppers, none on passive reading. | `BRIEF.md` "Haptics" section |
| E-5 | **Local-first, no account, honest claims.** No inflated matching claims, no "AI" fluff. | `BRIEF.md` |
| E-6 | **44 px touch minimum; 12 px label / 13 px hint text floor; accessibility is protected.** | `docs/SPEC.md` U-1, U-3, U-4 |

## Sources

### Category leaders

**S-1 Huntr** (job tracker, Medium). Desktop-first Kanban with many columns; its mobile app and web view reduce to a list per status with a status picker. Strength: it treats "what to do next" (tasks, due dates) as a first-class object on cards. Weakness: dense chrome, upsell surfaces, per-user cloud account.
**S-2 Teal** (job tracker, Medium). Kanban tracker plus job saver, contacts, reminders, analytics. The mobile experience is a shrunken web board: the same failure this issue names. Takeaway: the category leader has *not* solved phone-first, so the opening is real.
**S-3 Simplify** (job tracker and autofill, Medium). Tracker is a table/list by status with a status chip you change with one tap, rather than dragging. Takeaway: in this category the phone idiom that works is list plus chip, not columns plus drag.

### Closest structural analogue

**S-4 Trello mobile** (boards, Medium). Shows one list at a time, full width, with horizontal swipe between lists and a list-name header. Moving a card is a tap on the card, then "Move"; drag exists but is secondary. Takeaway: a Kanban board survives on a phone only when it becomes one column at a time.

### Platform guidance

**S-5 Material 3 Navigation bar** (High). A bottom bar for 3 to 5 top-level destinations on compact windows, each with an icon and a label, the active one indicated clearly; it moves to a navigation rail on medium/expanded widths.
**S-6 Material 3 Segmented buttons / tabs** (High). For switching among a small set of mutually exclusive views in the same context, use segmented buttons (2 to 5 options) or tabs, with the selected option unmistakable; swipe between tab pages is supported but must never be the only way.
**S-7 Material 3 touch targets and accessibility** (High). Minimum 48 dp interactive size (the house 44 px floor in E-6 is the stricter portfolio statement of the same rule); provide non-gesture alternatives to every gesture action.
**S-8 Material 3 Snackbar with Undo** (High). A reversible action is confirmed with a short, non-blocking message with an Undo action, not a modal dialog.
**S-9 Material motion** (High). Motion should explain a change (where something went), be short, and respect the user's reduced-motion setting.
**S-10 Android large-screen / foldable guidance** (High). Window size classes drive layout: compact uses one pane; expanded may use list-detail (two panes). Foldables are handled by window size, not by device name, and state survives a fold/unfold (continuity).
**S-11 Material 3 Empty states and text hierarchy** (Medium). An empty state is one illustration or mark, one sentence saying what belongs here, and the one action that fills it.

### "Today" surfaces

**S-12 Things 3 "Today"** (High). The home view is "what is for today", not the whole database; completing an item gives a small, satisfying check animation, and the list becomes visibly shorter. When it is empty it says so plainly.
**S-13 Todoist "Today" and Upcoming** (High). Overdue items sit at the top of Today in their own labeled group; the count is shown once, in the header.

### Momentum

**S-14 Streak mechanics (Duolingo, Todoist Karma, Apple Fitness rings)** (High). Visible momentum raises return rate; the documented failure is loss-aversion pressure, which produces guilt and abandonment. Todoist-style weekly goals and Apple-style rings tolerate missed days.

## Pattern rules

Each rule states what to do and the source(s) it traces to. These are the only rules the brief may implement.

| ID | Rule | Traces to |
|---|---|---|
| R-1 | On a compact (phone) window, show **one stage at a time**, full width. | S-4, S-5/S-10 (compact = one pane), E-3 |
| R-2 | Switch stages with a **segmented stage selector** at the top of the board; swipe between stages is an *addition*, never the only path. | S-6, S-4, S-7 |
| R-3 | Move a job by **tap** (a "Move to" sheet or a single chip), never drag. Drag is not offered on touch. | S-3, S-4, S-7, E-3 |
| R-4 | A reversible move is confirmed by a **snackbar with Undo**, not a dialog. | S-8, E-1 |
| R-5 | **Bottom navigation** with 3 to 5 labeled destinations on compact windows. | S-5 |
| R-6 | The home screen is a **"Today" view**: items needing action now, grouped (overdue, due today, coming up), headline first. | S-12, S-13, S-1 (due dates on cards), E-2 |
| R-7 | The Today headline **count appears once**, in the header; stage counts have a **single source** (the stage selector) and nowhere else. | S-13, E-2, issue #32 (d) |
| R-8 | **No decorative gradient or blurred orb behind content.** Flat calm surface; color is reserved for meaning (stage, due state). | E-1 |
| R-9 | Every card shows **the next action and its date** before secondary metadata. | S-1, S-12, E-2 |
| R-10 | An empty state is **one mark, one sentence, one action**; in Today, all-clear is stated plainly and warmly. | S-11, S-12, E-1 |
| R-11 | A completed meaningful action gets a **short acknowledgment** that makes the list visibly change (item leaves, count drops). | S-12, S-9 |
| R-12 | **Momentum is shown as a gentle weekly rhythm, never a loss-aversion streak.** No red, no "you broke it". | S-14, E-1 |
| R-13 | **Motion explains change and is short;** with reduced-motion on, it is replaced by an instant state change. | S-9, E-6 |
| R-14 | **Touch targets at least 44 px; labels at least 12 px; hints at least 13 px.** | S-7, E-6 |
| R-15 | **Layout follows window size, not device.** Folded = phone portrait rules. Unfolded (expanded width) may show two stages side by side; state survives fold/unfold. | S-10, issue #32 target |
| R-16 | **Haptics follow the portfolio vocabulary:** confirm-type on primary confirms, light tick on the stage-move stepper, none while reading. | E-4 |
| R-17 | **Adding a job is the lowest-cost action on the board:** one persistent, thumb-reachable add control. | S-2/S-3 (job saver is the category's core loop), E-3 |
| R-18 | **Preserve what already works:** accessibility semantics (roles, `aria-pressed`, live regions, focus-visible), plain-language copy, honest match claims. | E-6, E-5 |
