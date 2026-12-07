# JobLedger design constraints

Status: GOVERNING. This file sets the bar for JobLedger's design. Where the shipped code differs, the code is the thing to change: the liquid-glass look in `src/style.css` is being retired (Jason ruled out glass on 2026-12-02, see Decision log; migration is tracked in jobledger issue #304). Requirements that this file designs against live in `docs/REQUIREMENTS.md`.

**How to read this file.** Every rule carries a bracketed source naming the ruling or document it comes from. A rule with no ruling behind it is marked *(pending Jason's confirmation)* and does not govern reviews until confirmed (see the UI PR checklist). The portfolio standard and the app plans are copied into `docs/design/` so every citation resolves inside this repo (section 6).

## 1. Visual style

- **Flat token surfaces (Jason, 2026-12-02: portfolio flat rule).** Target look: body on a plain `--bg`; panels, tabs, stage strip tiles, columns, cards, chips and inputs are flat `--panel` surfaces with one hairline outline, no blur, no gradient, no translucency. The shipped CSS (`--glass`, `--glass-2`, `--glass-edge`, `backdrop-filter`) is the look being retired; do not add new glass.
- **Reduced motion.** `prefers-reduced-motion` removes transitions. The existing `@supports not (backdrop-filter)` and `prefers-reduced-transparency` flat fallbacks are the target look, so they become the default.
- **Palette.** Light: bg `#e9edf4`, panel `#fff`, ink `#101828`, muted `#5a667a`, accent `#3b4fe0`, good `#167a4a`, warn `#92600a`, bad `#b0352d`. Dark: bg `#0c111b`, panel `#162033`, ink `#eaf0fa`, accent `#8195ff`, good `#5fd39a`, warn `#f0be5c`, bad `#ff8d84`. Follows the system scheme unless `data-theme` is set.
- **Stage colours** `--st0..--st4` (Saved, Applied, Screen, Interview, Offer): `#7a869c`, `#3b4fe0`, `#0f8aa6`, `#a55bd6`, `#1c9a5d` (dark variants lighter). A stage is always paired with its name or position, not colour alone.
- **Type.** Display face `Avenir Next` / `Segoe UI Variable Display` / system sans for headings (negative letter-spacing, balanced wrap); body system sans 15px; `--mono` (`JetBrains Mono` or system mono) 11.5px uppercase for eyebrow labels.
- **Shape.** Panels and columns 14 px radius, tabs and inputs 9 to 12 px, logo tile 9 px. Max content width 1200 px. Board is five columns of at least 220 px with horizontal scroll.
- **Focus.** `:focus-visible` 2 px accent outline with 2 px offset on buttons, links, inputs.
- **Haptics.** The portfolio vocabulary is canonical and every JobLedger haptic uses one of its five tokens: `tapLight`, `confirmSuccess` and `selectionTick` (the three canonical tokens), plus `warn` and `toggle` where needed (Decision log 2026-12-02). Surface rules: confirm-type (`confirmSuccess`) on primary confirms, light ticks (`selectionTick`) on steppers, none on passive reading surfaces (`docs/SPEC.md` addendum H-1 to H-5; `BRIEF.md` Haptics section). Which surfaces use `tapLight` is not yet specified (pending Jason's confirmation). Per the SPEC addendum, the code's current `haptic('confirm')` / `haptic('tick')` calls are not yet bound to these tokens; binding is owed.

## 2. UX quality bar

- Add a job in one tap to an inline form with only Company and Title required; paste a posting link or text with minimal typing.
- The pipeline is obvious at a glance: stage strip with counts always visible, five columns, closed jobs behind an explicit toggle.
- **Touch.** Phone targets at least 44 px (SPEC U-1; use 48 px for new controls to match the portfolio floor) for buttons, tabs, stage steps and inputs. Moving a job between stages costs at most 2 taps on touch devices (SPEC Req. 9); drag-and-drop is never the only path.
- **Phone text floor.** Labels at least 12 px, hints at least 13 px (SPEC U-3). The board hint text must describe the interaction the device actually has.
- **Empty and error states** already set the bar: first-run empty state with a next action, per-column and per-panel empties with guidance, search-no-results with the query echoed and a Clear action, inline form errors with `role="alert"`, a specific actionable save-failure toast, restore behind a two-step confirm that names the job count.
- **Accessibility to protect** (SPEC U-4): ARIA tablist and roles, `aria-pressed` stage steps, labelled icon buttons, live-region toasts, `focus-visible`, reduced motion and reduced transparency. A TalkBack pass on the board and job views is part of on-device QA.
- **Copy honesty.** Matching claims use the eval number as measured (80% match accuracy, zero false matches, held-out) or nothing; no "AI-powered" language. Local-first wording: data stays on the phone, optional sync goes to the user's own Drive.
- Free tier is generous and honest; the one-time Pro price and the free limit are stated plainly.

## 3. Wow criteria

| # | Criterion | Check |
|---|---|---|
| W1 [BRIEF.md/SPEC.md: tracker slower than a spreadsheet loses; Req. 9 at most 2 taps] | **Faster than a spreadsheet.** Add a job quickly from the Board (proposed target: under 15 seconds); a stage change from the board in at most 2 taps on touch. | Timed run on the Fold cover screen. |
| W2 [Decision log 2026-12-02; style.css fallbacks; SPEC U-4] | **Flat and legible.** Flat token surfaces with one hairline outline in light and dark; no new glass, blur or translucency; identical legibility with transparency reduced. | Screenshots in light, dark and reduced-transparency. |
| W3 [`docs/SPEC.md` section 4: the stage strip "is clear at a glance"; `docs/design/portfolio-design-playbook-2026-11-28/portfolio-design-playbook.md` section 3.1: "The top of the screen is understandable in one to two seconds"] | **The pipeline reads in two seconds:** counts per stage and what needs follow-up today are visible without scrolling on the cover screen. | Automated: `tests/test_ui.py` `test_w3_strip_and_due_badge_above_the_fold_at_360x740` (360x740, 12 jobs, one follow-up due; strip and due badge must end above 740 px, including with an update banner up). |
| W4 [SPEC U-2] | **Phone board is not a side-scroll exercise:** one column or stacked stage list at 560 px and below, with the strip as navigation (SPEC U-2). | Cover-screen screenshot. |
| W5 [SPEC section 4 follow-up tracking] | **Follow-up is the signature moment:** due state shows as a pill on the card and is collected in Pulse with an Open action. | Seed a due follow-up; check card and Pulse. |
| W6 [SPEC haptics addendum] | **Haptics per the SPEC addendum:** one confirm-type haptic per primary confirm, ticks on steppers, none on reading surfaces; always paired with a visual or ARIA-live equivalent. | Call-site audit against the H-2, H-3, H-4 lists. |
| W7 [BRIEF.md copy rules] | **Numbers and match claims are honest and traceable** (eval figure as measured, requirement matches show the supporting resume line). | Copy review. |

**Ship gate: beat the incumbent (Jason, 2026-12-02).** Every screen is judged against no incumbent (Jason, 2026-12-02): the bar is that it looks great and is easy to use, judged against award-winning Android and iPhone apps. The app does not ship while any core flow is worse than the incumbent on taps to complete the core action, touch-target size (48 dp floor), empty and error states, one-hand use, and visual polish. Test builds are verdicted on a real device against the incumbent; each "worse than incumbent" finding is a P1 board item. Day-one design bar (Jason, 2026-12-02): modelled on the best-looking, easiest-to-use award-winning Android and iPhone apps, and the app ships only when Jason would be happy to use it himself; dates flex, the bar does not.

## 4. Screens and flows

From `docs/SPEC.md` section 4 (UX design review of the core flows) and README:

**Board** (stage strip with counts, five columns Saved/Applied/Screen/Interview/Offer, closed-jobs toggle, search), **Add job** (inline form, Company and Title required, paste posting), **Job view** (stage track, contacts and "Contacted today", follow-up date, interviews, prep checklist, resume match Match/Partial/Gap, email draft), **Pulse** (everything due in one list, analytics), **Data tab** (backup/restore with two-step confirm, optional Drive sync), first-run empty state. Play-build additions: touch stage move, share-intent add, Pro purchase (BRIEF.md, SPEC.md section 6).

## 5. Off-limits

- No resume builder, job-board aggregation, auto-apply, accounts or cloud on our servers, team features, or subscriptions (`docs/SPEC.md` section 3 out of scope; `BRIEF.md`).
- No inflated matching claims and no "AI-powered" language; quote the eval (80%, zero false matches, held-out) as measured or not at all (`BRIEF.md` copy rules).
- Drive sync is never load-bearing; the demo/no-sync build stays fully usable (`BRIEF.md`).
- Drag-and-drop is never the only way to move a job (`docs/SPEC.md` A-2, Req. 9).
- No haptics on passive reading surfaces (`docs/SPEC.md` haptics addendum H-4).
- Do not regress the accessibility features listed in SPEC U-4 in the native Android build (`docs/REQUIREMENTS.md`, Android release).

## 6. Supporting docs

Every deeper design document found, with what it covers. Existing docs stay as supporting material; new design decisions go into this file, not new loose files. The requirements this design serves are in `docs/REQUIREMENTS.md`, which governs over the plans and reviews below wherever they conflict.

| Path | Covers |
|---|---|
| `docs/REQUIREMENTS.md` | Governing requirements: product, pricing, billing, sync, Android release (native app). Read with this file |
| `BRIEF.md` | Android productize plan (committed 2026-12-01 from the app-plans document `jobledger-android.md`); "Haptics (portfolio design standard, Jason 2026-11-24)" section |
| `docs/SPEC.md` | Review and refined requirements: section 4 UX review of core flows, section 5 UI improvements U-1 to U-5, requirements 9 and 12, "Haptics standard (RB-1)" addendum H-1 to H-5 |
| `README.md` | "Liquid-glass interface in light and dark, usable at phone width"; screenshots `docs/board-light.png`, `job-dark.png`, `pulse-phone.png`, `docs/screenshots/` |
| `src/style.css`, `src/index.template.html` | The glass tokens and orbs as built |
| `docs/play-listing-copy.md` | Listing copy rules |
| `docs/design/jobledger-android.md`, `docs/design/jobledger-review-and-requirements.md` | The app plans BRIEF.md and SPEC.md were committed from: Android productize plan, code review and refined requirements |
| `docs/design/portfolio-design-playbook-2026-11-28/portfolio-design-playbook.md`, `docs/design/portfolio-design-playbook-2026-11-28/wds/DESIGN.md` | Portfolio standard (Wak Design System v1): ethos, haptics 1.5, habits 1.6, touch floor 48dp, acceptance checklist section 6; SPEC U-1 sets this app's 44 px phone floor |
| `docs/design/wow-substrate-spec.md` | Pointer to the Wow Substrate Spec v1.2 (kept in the Daily Lift repo) plus the five-token haptic summary; the spec names JobLedger's signature object as the pipeline board |
| `docs/design/design-first-playbook.md` | Portfolio-wide design-first gate (Jason, 2026-11-08) |

The playbook and app plans were previously only in Maren's workspace; they are now copied verbatim from her 2026-12-02 handover. Paths inside them that name the old workspace are historical. No JobLedger-specific visual-style document exists beyond them; the visual style above is read from `src/style.css` and README.

### Where the rules live (summary)

- `docs/SPEC.md` section 4 (UX design review of the core flows) and section 5 (UI improvements U-1 to U-5: 44 px targets, phone board layout, text floors, accessibility to protect, icon and splash); section 6 requirements 9 and 12 (touch pipeline, touch sizing).
- `BRIEF.md` and `docs/SPEC.md` "Haptics standard (RB-1)": the normative haptic vocabulary, confirm surfaces, stepper surfaces, passive surfaces, with the call-site audit lists.
- `README.md`: describes the glass interface as built. It is the shipped look being retired (section 1), not the target.
- Portfolio standard: the Wak Design System (`docs/design/portfolio-design-playbook-2026-11-28/wds/DESIGN.md`, `docs/design/portfolio-design-playbook-2026-11-28/portfolio-design-playbook.md`). SPEC U-1 already adopts a 44 px phone bar as the house standard.
- This file adds the visual style in one place, the wow bar and the UI PR checklist. `docs/REQUIREMENTS.md` holds the requirements it designs against.

## UI PR checklist

The reviewer grades the PR against the items marked **binding**. Each binding item cites the ruling it comes from. Items marked **pending** have no ruling behind them yet; they are proposals, do not gate a review, and become binding only when Jason confirms them (open decision in `docs/REQUIREMENTS.md`).

1. **Pending.** Do all colours come from the `:root` tokens (light and dark), with no new hex in the stylesheet or TypeScript?
2. **Binding** [Decision log 2026-12-02, flat rule]. Does new UI use flat `--panel` token surfaces (no glass, blur or translucency)?
3. **Binding** [SPEC U-1, U-3; portfolio 48 dp floor, ship gate 2026-12-02]. At 560 px width, are existing phone targets at least 44 px and new controls at least 48 px; are labels at least 12 px and hints at least 13 px?
4. **Binding** [SPEC Req. 9, section 2 above]. Can every drag action also be done by tap (at most 2 taps) on touch?
5. **Binding** [SPEC U-4]. Does every control have a `:focus-visible` outline, a label and a correct ARIA role or state?
6. **Pending.** Is a stage, due or error state conveyed by more than colour (name, icon, position or text)? (Proposed from WCAG-style practice; the SPEC stage strip already pairs colour with name.)
7. **Binding** [SPEC section 4, empty and error states]. Does it have designed empty, error and no-results states with a next action?
8. **Binding** [BRIEF.md Haptics section; SPEC H-1 to H-5; Decision log 2026-12-02 vocabulary row]. If it adds a confirm or stepper, does it use only the portfolio vocabulary (`tapLight`, `confirmSuccess`, `selectionTick`, `warn`, `toggle`) on the surfaces the addendum lists, with no haptic on passive surfaces and a visual or ARIA-live equivalent?
9. **Binding** [BRIEF.md copy rules; Decision log 2026-12-02 copy honesty]. Does the copy avoid inflated matching claims and "AI-powered" language?
10. **Pending.** Does the PR show phone-width and desktop screenshots (light and dark), or name what was not run?
11. **Binding** [Ship gate, Jason 2026-12-02]. Is every core flow at least as short as the bar set in section 3 on taps, touch-target size, empty and error states, one-hand use and visual polish? A "worse" answer fails the PR.

## Decision log

Every design or UX decision goes here, dated, with who decided it and where it is recorded. A decision that changes older text must also fix that text or point here. Newest decisions are authoritative.

### Open decisions (needs Jason)

- **Pro gate:** answered 2026-10-20 in Jason's response to the review: job-fit matching stays free and the free cap is 20 applications with closed jobs counted. The Decision log row of 2026-12-02 says "15 to 25". Confirm 20 (`docs/REQUIREMENTS.md` R-14 and section 5, item 3).
- **Restore re-timestamps records (data integrity):** `Tracker.saved()` in `src/engine/phone-sync.ts` stamps every differing record with the current time on restore, so a restored snapshot can outrank newer edits from another device and resurrect records that device deleted. The restore confirm warns only about local replacement. Fix it, or accept it and say so in the confirm? (Recommendation: fix before the next restore-path change.) Source: retired CHATGPT.md and GROK.md, 2026-12.
- **Sync tie rule:** per-record last-writer-wins, with ties going to the remote copy (`mergeItems()` in `src/engine/gsync.ts`). Confirm this is the intended rule. `gsync.ts` is duplicated verbatim in the Daily Lift repo, so any change must be mirrored there until the duplication is settled. Source: retired CHATGPT.md and GROK.md, 2026-12.
- **Review priority order:** restore and sync semantics first, then sync conflicts, backup and restore, test coverage, touch UX, release hygiene. Keep this as the review order for lane reviews, or retire it? Source: retired CHATGPT.md and GROK.md, 2026-12.
- **Test coverage rule:** a PR that changes `src/engine/` or `jobledger/` without test changes gets a follow-up at minimum. Keep it as a lane rule? (Recommendation: keep.) Source: retired GROK.md, 2026-12.
- **Release hygiene:** the server, app and demo builds stay behaviourally separate: no demo-only or self-host-only panels in consumer builds, and no service worker where it does not belong. Keep it, and in which section of this file? Source: retired CHATGPT.md and GROK.md, 2026-12.
- **Evidence labels for reviews:** every finding is labelled CONFIRMED or SPECULATIVE, a "checked and cleared" claim names what was searched, and dead code is a first-class finding class. Keep these for lane reviews? (Recommendation: keep.) Source: retired CHATGPT.md, GROK.md, COPILOT.md and GEMINI.md, 2026-12.
- **Public copy wording:** public copy never uses the word "peptides". Does this rule apply to JobLedger copy, or is it portfolio-wide only? Source: retired GEMINI.md, 2026-12.

| Date | Decision | Decided by | Source | Supersedes |
|---|---|---|---|---|
| 2026-10-22 | Desktop capture companion (bookmarklet to own-device handoff) is in v1 scope; production appId com.jasonzawacki.jobledger is permanent | Jason | docs/SPEC.md decisions added 2026-10-22 | - |
| 2026-11-24 | Haptics are a portfolio-wide design standard: confirm-type on primary confirms, light ticks on steppers, none on passive reading | Jason | BRIEF.md Haptics section; docs/SPEC.md addendum H-1 to H-5 | - |
| 2026-12-02 | SUPERSEDED: canonical haptics confirm/tick/toggle/warn (Android CONFIRM/SEGMENT_TICK/TOGGLE_ON\|OFF/REJECT) | Jason (ops-seat chat 2026-12-02) | ops-seat chat 2026-12-02 | superseded by the revised haptic vocabulary row below |
| 2026-12-02 | Haptic vocabulary: tapLight/confirmSuccess/selectionTick canonical + warn + toggle added | Jason | ops-seat chat 2026-12-02 | supersedes the earlier confirm/tick/toggle/warn row and the "nothing outside these three tokens ships" line (Wow Substrate Spec v1.2 W-HAPTIC; amended in the Daily Lift copy, summarised in docs/design/wow-substrate-spec.md) |
| 2026-12-02 | Ship gate: beat the incumbent on UX/UI, built from award-winning Android and iPhone design; ships when Jason would be happy to use it | Jason | ops-seat chat 2026-12-02 | any advisory reading of the incumbent comparison |
| 2026-12-02 | Jobledger has no incumbent to beat; the bar is that it looks great and is easy to use, modelled on award-winning Android and iPhone apps | Jason | ops-seat chat 2026-12-02 | the proposed Huntr/Teal/Simplify incumbents |
| 2026-12-02 | Jobledger follows the portfolio flat rule: flat token surfaces, no glass or blur; glass stays Hero Widgets' and Dockside's identity | Jason (rec. accepted) | ops-seat chat 2026-12-02 | the liquid-glass-over-gradient look in README and src/style.css |
| 2026-12-02 | Drive sync is not in v1: file-only backup and restore (no Google sign-in, no OAuth verification) | Jason (rec. accepted) | ops-seat chat 2026-12-02 | BRIEF.md open question 1 |
| 2026-12-02 | Listing name is plain 'JobLedger', subject to a Play Store collision check the seat runs | Jason (rec. accepted) | ops-seat chat 2026-12-02 | BRIEF.md open question 4 |
| 2026-12-02 | The public name is Roleboard (working name pending Jason's free USPTO check of 'role board' in classes 9, 35 and 42 and a direct Play and App Store search); the repo, package ID and display-name rename wait for that result. FOOTHOLD, CAIRN, FIELDBOOK, RUNGS and HUNTLOG were rejected on collisions | Jason | ops-seat chat 2026-12-02; handover/audits/name-screening-5-2026-12-02.md | the 'JobLedger' name ruling logged earlier today |
| 2026-12-02 | Price: $9.99 launch, $12.99 list, one-time, no subscription. Free tier tracks a real search (15 to 25 applications) | Jason (rec. accepted) | ops-seat chat 2026-12-02; handover/audits/pricing-audit-portfolio-2026-12-02.md | the open price-point item ($9.99 to $14.99) |
| 2026-12-03 | Design intent for every app: beat the named incumbent on UX and UI, borrowing the best patterns from award-winning apps that excel at each thing (borrow the pattern, name the source in the PR, never copy assets or branding) | Jason | ops-seat chat 2026-12-03 | - |
| 2026-12-07 | DESIGN.md is the governing design standard (was DRAFT). Requirements it serves are in docs/REQUIREMENTS.md. Checklist items with no ruling are marked pending and do not gate reviews | Seat (issue #878, Maren audit 2026-12-05); awaiting Jason's confirmation of the pending items | docs/REQUIREMENTS.md; issue #878 | the DRAFT status line |
| 2026-12-05 | JobLedger's Android release is a native app, not a Capacitor (WebView) wrap of the TypeScript SPA. Capacitor, WebView storage and WebView OAuth wording in the review, SPEC and BRIEF is superseded | Jason, per the Maren audit of 2026-12-05 (ruling text not found in the repo; confirm the source) | issue #878; docs/REQUIREMENTS.md section 3 | the Capacitor-wrap plan in BRIEF.md, docs/SPEC.md section 6 and docs/design/jobledger-review-and-requirements.md section 6 |
