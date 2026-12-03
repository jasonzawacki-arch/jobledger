# JobLedger — Code Review & Refined Requirements for the Android Release

> The JobLedger spec, committed to the repo on 2026-12-01 from the workspace app-plans document (jobledger-review-and-requirements.md) so it is reachable from build sessions. Content unchanged from the source.

> **Decisions added 2026-10-22 (Jason):** (1) The desktop capture companion (bookmarklet → own-device handoff for job postings) is IN v1 scope. It must preserve the no-cloud-ingestion stance — capture hands the posting to the user's own device, never to a vendor server. Source: competitor comparison 2026-10-22, candidate item 7 / O-6. (2) Production appId is `com.jasonzawacki.jobledger` — confirmed, permanent.

**Written 2026-10-20, from a full read of the public repo `jasonzawacki-arch/jobledger` (main, last pushed 2026-10-15) plus local execution of the build and test suites.** This refines — and where noted supersedes — the gap list in `jobledger-android.md`. Nothing in the repo or the ship plan was modified.

**Verification performed, not just read:** `npm run typecheck` passes; `npm run build` produces all three bundles (server 84 KB, phone 173 KB, demo); the CI Python subset runs **87/87 green** locally; the browser suites (test_ui, test_phone, test_matcher_parity, test_gsync) run green once the preview build exists (one gsync test needs the `preview/build_preview.py` layout, see Finding G-1). Zero TODO/FIXME markers exist anywhere in the codebase.

---

## 1. Current state — what the app actually does today

JobLedger is a local-first job application tracker with one TypeScript interface (`src/app.ts`, ~54 KB, string-rendered views with delegated event handlers) running identically in three modes, selected at boot:

- **Server mode** — Python/Starlette backend (`jobledger/api.py`, `jobledger/service.py`, SQLite via `jobledger/db.py`, schema v4 with versioned migrations that refuse newer databases). Adds Fill-from-link posting fetch (`jobledger/posting.py`, SSRF-guarded) and optional Anthropic wording suggestions (`jobledger/rewrite.py`).
- **Phone mode** — a TypeScript twin of the server rules (`src/engine/local.ts`) intercepting the app's own `/api` fetches in-page (`install()` in `src/engine/local.ts`). Data is the whole dataset as one backup-format record in IndexedDB, localStorage fallback (`src/engine/store.ts`).
- **Demo mode** — same phone engine, sample data from the server's demo loader, never saved, dates rolled forward so it always looks current (`src/engine/demo-setup.ts`, `preview/build_preview.py`).

Features verified in code, matching the README closely: five-stage board (Saved/Applied/Screen/Interview/Offer) with HTML5 drag-and-drop and a closed-jobs section (`board()` in `src/app.ts`); per-job history timeline, contacts with "Contacted today," interviews with Google Calendar links, prep checklists, follow-up date + 10-day idle nudge with plain-language explanation (`src/app.ts:203`), .ics/Google Calendar reminder export (`jobledger/reminders.py` and the twin in `src/engine/local.ts`); Pulse analytics (response rate, median days-to-reply, per-source results, funnel by furthest stage reached); resume-to-posting matcher in **both** Python and TypeScript with a parity test forcing identical results (`tests/test_matcher_parity.py`) and a held-out eval whose floor is test-enforced (`eval/`, `tests/test_eval.py` — the honest 80% / zero-false-matches number); CSV import/export with spreadsheet-formula injection guarding; validated all-or-nothing JSON backup/restore (`restore()` in `src/engine/local.ts` — field-level validation, size caps, duplicate-id rejection); optional Google Drive sync, per-record last-writer-wins with tombstones and a first-sync combine/keep/replace choice (`src/engine/gsync.ts`, `src/engine/phone-sync.ts`).

**Doc-vs-code drift found (small, but real):**

- **D-1. The "103 tests" figure is stale.** There are **121 test methods** across `tests/*.py` today (test_service 34, test_ui 19, test_api 17, test_posting 15, test_phone 10, test_rewrite 10, test_matcher 5, test_main 5, test_gsync 3, test_matcher_parity 2, test_eval 1). The suite grew past the number quoted in the ship plan — update the plan, the resume never quotes a count, so nothing public is wrong.
- **D-2. The ship plan's sync-conflict rule is misstated** (see Gap 6). The plan says tests should assert "last-writer-wins per field"; the implementation is **per-record** LWW with ties going to the remote copy (`mergeItems()` in `src/engine/gsync.ts`).
- **D-3.** Everything else material in the README checks out against code — restore semantics, server-only Fill-from-link, demo restrictions, sync mechanics, the shared OAuth client ("one ID works for both Daily and JobLedger" — the client ID is committed in `src/engine/gsync-config.ts`, which is correct; client IDs are public by design). This README is unusually honest; keep it that way.

## 2. Gap analysis

### The ship plan's six gaps, verified

**Gap 1 — Android packaging: OPEN, untouched, as expected.** No Capacitor config, no `android/` project, no native code anywhere in the repo (`package.json` has exactly one devDependency: typescript). The raw materials are good: a complete PWA manifest with a maskable icon (`src/pwa/manifest.webmanifest`, `src/pwa/icon-*.png`), safe-area-inset handling in the CSS, and a bundler (`build.mjs`) that already emits per-target single-file builds — a fourth "play" target is a small extension of an existing pattern, not new machinery. The `dataExtractionRules`/`allowBackup` decision is not yet applicable (no Android project exists) and becomes sharper here than in Daily Lift: see new gap N-3.

**Gap 2 — Billing: OPEN, untouched.** There is no entitlement, gate, or purchase code of any kind (the only `gate()` in `src/app.ts` is the server access-token prompt). The free-tier cap the plan proposes has a natural enforcement point — `addJob()` exists in both engines (`src/engine/local.ts`, `jobledger/service.py`) — but note the cap must be enforced identically in the phone engine only for the Play build; the server build should stay ungated (it's the user's own software). That argues for enforcing the cap in the Play build target, not in shared engine code.

**Gap 3 — Drive sync in the Play build: OPEN, and harder than the plan implies.** Sync works today in the PWA because Google Identity Services runs in a real browser tab on the authorized origin `jasonzawacki-arch.github.io` (setup documented in README §1; `GoogleAuth` in `src/engine/gsync.ts` loads `accounts.google.com/gsi/client` and uses the token-client popup flow). Inside a Capacitor WebView, three things break: (a) the WebView origin (`https://localhost` / app scheme) is not the authorized JavaScript origin; (b) Google blocks OAuth flows in embedded WebViews (`disallowed_useragent`) — the GIS popup flow is exactly that shape; (c) popup windows are unreliable in a bare WebView. The realistic fixes are a native sign-in plugin or a Custom-Tabs + app-link redirect flow — real work, not a config change, and `gsync.ts` is **duplicated verbatim in Daily Lift** (header comment, `src/engine/gsync.ts:1`), so any fix has to be made twice or the file re-shared. This strengthens the plan's Option B lean for v1 (see Decisions).

**Gap 4 — Privacy policy + listing: OPEN, with more surface than the plan lists.** The plan's copy ("data on-device; optional sync to your own Drive; no analytics, no ads") is true, but the phone build contains **four** user-initiated egress paths the data-safety declaration and policy must each name precisely: Drive sync (user's own Drive, `drive.appdata` scope only); Google Calendar template links, which send the event text to Google when tapped (`reminderPanel()`/`calLink()` in `src/app.ts`); the optional BYO Anthropic key, which sends one resume line + one requirement to Anthropic per suggestion (`rewrite` in `src/api.ts`, header-only key, never stored in backup); and remote-server mode (user's own server, `src/engine/phone-setup.ts`). All are opt-in and user-triggered — a clean story, but it must be told exactly.

**Gap 5 — Closed testing: OPEN** (process item; nothing in code to verify — the plan's advice to re-check Google's current per-app testing requirement at pickup stands).

**Gap 6 — Test/QA: PARTIALLY CLOSED, with one real defect.** The suite is green (verified locally, above) and browser tests cover the right flows. But:

- **G-1 (defect): `tests/test_gsync.py` runs in no CI job.** `.github/workflows/ci.yml` runs 10 of the 11 test modules; the Drive-sync tests — covering the two-device merge, the expired-token path, and sync-not-offered-in-demo — are in neither the python job nor the browser job. They pass locally (with the preview build present), but a sync regression would ship invisible. One line in the browser job fixes it.
- **G-2:** The plan's proposed new tests (billing state machine, free-tier limit) don't exist yet — expected, they land with Gap 2. The proposed sync-conflict test should assert the **implemented** rule (per-record LWW, tie → remote; D-2), not the plan's per-field wording.
- **G-3:** `test_gsync`'s demo-layout dependency (it serves `dist/app` and expects `demo/` beside it, which only exists after `preview/build_preview.py`) is undocumented in the test file — the next person to run it standalone will chase a phantom failure, as I briefly did.

### New gaps found in this review

- **N-1 (data integrity, sync-on only): Restore silently wins sync.** Restoring a backup replaces the dataset (`restore()` in `src/engine/local.ts`); on the next save, the sync tracker's snapshot diff (`Tracker.saved()` in `src/engine/phone-sync.ts`) stamps every differing record with *now*, so the restored snapshot out-ranks newer edits made on the other device since the backup — and records the other device deleted can resurrect. The restore confirm dialog (`dataView()` in `src/app.ts`) warns about local replacement only. For a Play build with sync on, restoring needs an explicit "this will also overwrite your synced copy" step, or a post-restore sync pause.
- **N-2 (sync hygiene): Tombstones never expire.** Deleted records persist as `{v: null}` entries in the change-time map forever (`Tracker.items()` in `src/engine/phone-sync.ts`, `saveMeta()` in `src/engine/store.ts`), so `jobledger-sync.json` grows monotonically with every deletion, forever. Negligible for years, but a one-line compaction (drop tombstones older than the oldest plausible offline window once all devices have synced past them) belongs on the someday list before it becomes a payload problem.
- **N-3 (release-critical decision): WebView storage durability.** The phone build's entire database is one IndexedDB record rewritten per change (`src/engine/store.ts`). In a browser that's acceptable; in a Capacitor WebView, IndexedDB lives in WebView storage, which Android can evict under storage pressure, and `navigator.storage.persist()` (requested via `keepData()` in `src/engine/store.ts`) has inconsistent WebView support. Jason's own data has lived in Chrome's storage fine — Play users get one silent-eviction story and a 1-star review that says "ate my job search." The Android build needs an explicit decision: verify IDB persistence on-device under the Capacitor build (including after OS storage pressure and app updates), or move the store behind the same `load()/save()` interface (`src/engine/store.ts`) to a native-backed store. The interface is already cleanly isolated, which makes this a contained change if it goes that way.
- **N-4 (build hygiene): The service worker must not ship in the Play build.** `src/app.ts:639` registers `sw.js` in every non-demo mode; `build.mjs` stamps its cache version with `Date.now()` (non-reproducible builds). Inside Capacitor the SW is useless-to-harmful (stale-shell risk against the bundled assets) — the Play target should skip registration, the same way demo mode already does.
- **N-5 (dead weight in a consumer build):** Three panels are artifacts of the PWA/self-host distribution and are confusing or risky in a Play listing: "Where your data is kept" (connect the app to your own Python server — `wherePanel()` in `src/app.ts`, `src/engine/phone-setup.ts`), "Install on your phone" (instructions for installing the thing you're already running — `dataView()` in `src/app.ts`), and the Anthropic API-key panel (a paste-your-API-key field is store-review bait with near-zero consumer uptake — `data-key-form` in `src/app.ts`). All three should be build-target-gated off for Play; the mode machinery (`__JL_MODE__`, per-target boot files `src/boot-*.ts`) already supports exactly this.

## 3. Additions & improvements (ranked by value ÷ effort)

All items respect the house rules (local-first, one-time pricing, no accounts/backend). Anything subscription-shaped, account-shaped, or Teal-clone-shaped is excluded by design.

1. **A-1. Native follow-up notifications (LocalNotifications).** Today, reminders only reach a closed app via a manual .ics import or a Google Calendar link (`jobledger/reminders.py`, `reminderPanel()` in `src/app.ts`) — the single biggest mobile retention leak, and Daily Lift's build already establishes the plugin pattern. Medium effort, highest value: a job tracker whose nudges arrive is a different product from one whose nudges must be exported.
2. **A-2. Touch stage-move on the board.** Board drag is HTML5 drag-and-drop only (`dragstart`/`drop` handlers in `src/app.ts`) — it does not work with touch input at all. On the phone today, moving a job means open card → stage track → back (see §4). Either pointer-event drag or a per-card "Move to…" menu fixes the core loop. Medium/low effort, core-flow value.
3. **A-3. Android share-intent add ("Share → JobLedger").** The mobile-native equivalent of Teal's browser extension: share a posting's URL/text from Chrome or the LinkedIn app straight into a pre-filled add form. Medium effort (intent handling in the Capacitor shell + prefill plumbing into `jobForm()` in `src/app.ts`), high value — it attacks the #1 friction (getting jobs in) at the exact moment of intent.
4. **A-4. Paste-posting affordance in the phone add form.** Fill-from-link is server-only (`jobForm()` renders the button only when `MODE === 'server'`, `src/app.ts:113`); on the phone, the posting-text field — the input the matcher lives on — gets no guidance at all. A one-tap "paste from clipboard" into the description field plus a hint line ("On the phone app, paste the posting text — matching runs on it") is near-zero effort and rescues the feature users can't currently discover.
5. **A-5. First-run sample data.** The demo's seed machinery (`jobledger/seed.py`, `load_demo` in `jobledger/__main__.py`, date-rolling in `src/engine/demo-setup.ts`) can offer "Start with sample jobs" on first run, cleared by one tap. Low effort; an empty board teaches nothing, and Play conversion is decided in the first two minutes.
6. **A-6. Board quick actions.** "Contacted today" and "+1 week follow-up" exist in job view (`contactsPanel()` in `src/app.ts`) but not on cards. Surfacing them on the card removes the two most common open-the-job trips. Low effort.

**Out of scope (fights the house rules or the plan):** resume builder, job-board aggregation, auto-apply, accounts/cloud sync to our servers, team/B2B features, subscriptions — all already excluded by `jobledger-android.md`; this review found nothing in the code drifting toward any of them.

## 4. UX design review — core flows

**Add an application.** Board → "Add job" (1 tap) → inline form with only Company and Title required (`jobForm()` in `src/app.ts`) → submit. Genuinely fast for manual entry — Teal-parity on typing, better than a spreadsheet. Two frictions: the missing paste guidance (A-4), and the form opening inline above a horizontally-scrolling board, which on a narrow screen pushes the board down and loses the user's place; a dedicated add view would hold up better on the Fold's cover screen.

**Pipeline view.** The stage strip (counts per stage, always visible, `renderStrip()` in `src/app.ts`) plus five columns is clear at a glance on desktop. On phone widths the columns are `minmax(220px, 1fr)` with horizontal scroll (`src/style.css:65`) — on a cover screen you see ~1.5 columns, and the board's own hint ("Drag a card to another column to move it, or tap it to open," `src/app.ts:100`) describes an interaction touch users don't have (A-2). Stage changes via the job view's stage track are 1 tap once inside (`jobView()` in `src/app.ts`) — the fallback works, it's just a detour for the most frequent action in the app. Closed jobs are handled well: an explicit Show/Hide toggle with count, never silently mixed in.

**Follow-up tracking.** The strongest flow in the app. The job view explains the rule in plain words ("You set a date. It is flagged once that day arrives." / idle-day countdown, `src/app.ts:203`), the date is set/cleared inline with immediate save (`src/app.ts:534`), Pulse collects everything due into one list with Open buttons (`pulseView()` in `src/app.ts:263`), and due state shows on cards as a pill. The only gap is delivery: nothing reaches the user while the app is closed without the calendar detour (A-1).

**Drive sync setup.** Data tab → "Turn on sync" (1 tap) → Google sign-in → done; the first-sync-with-existing-data choice is three buttons with a one-line consequence summary ("Combine keeps every job; where both changed the same job, the newer change wins," `syncPanel()` in `src/app.ts`) — plain-language conflict UX most apps never manage. Ongoing friction is structural, not textual: Google access lasts ~1 hour without a server, after which a floating Sync chip (`#gsc`, injected by `src/engine/phone-sync.ts`, styled at `src/style.css:227`) appears when needed. That's honest engineering around a platform limit — but it's PWA-shaped honesty; in the Play build this flow is gated on Gap 3's resolution anyway.

**Empty and error states.** Consistently good: board/first-run empty state with a next action, per-column empties, per-panel empties with guidance text (People, Interviews, Prep), search-no-results with the query echoed and a Clear action (`boardResults()` in `src/app.ts`), form errors inline with `role="alert"`, restore gated behind a two-step confirm that names the job count, save-failure surfaced via a `jobledger:save-failed` event to a specific, actionable toast (`src/app.ts:636`). This layer needs no redesign for Play — only the first-run seeding offer (A-5) on top.

## 5. UI improvements

- **U-1. Tap targets are sub-Material.** `.btn` is `padding: 7px 13px` (~34 px tall) and `.tab` `7px 16px` (`src/style.css:118`, `src/style.css:55`); inputs ~38 px (`src/style.css:182`). Fine for mouse, cramped for thumbs — and Daily Lift's own UX bar (44 px minimum, already applied to a button in that codebase) is the house standard. Bump primary buttons, tabs, and stage steps to ≥44 px touch height in the Play target.
- **U-2. Phone board layout.** Five 220 px-minimum columns (`src/style.css:65`) make the primary phone view a side-scroll exercise. Options: snap-scrolling one-column-at-a-time with the stage strip as the column jumper, or a per-stage stacked list under a stage selector at ≤560 px. The strip already exists — wiring it as navigation is cheap.
- **U-3. Small text in the primary chrome.** At ≤560 px the stage strip drops to 10.5 px labels (`src/style.css:142`) and hints run 12.5–13 px throughout `src/app.ts`. On the cover screen (the device Jason actually uses) that's below comfortable reading size; a modest floor of 12 px for labels / 13 px for hints in the phone target.
- **U-4. Accessibility is already a strength — protect it in the port.** `focus-visible` outlines, `prefers-reduced-motion`, `prefers-reduced-transparency` (the liquid-glass orbs in `src/index.template.html` degrade gracefully — `src/style.css:143,175`), ARIA tablist/roles, `aria-pressed` stage steps, labelled icon buttons, live-region toasts. The Capacitor port must not regress any of it; add a TalkBack pass on the board and job views to the on-device checklist, since string-rendered DOM + WebView is exactly where focus order quietly breaks.
- **U-5. Icon/splash for Play.** The PWA icons (192/512/maskable, `src/pwa/`) are a valid starting point but Play/Capacitor want a proper adaptive-icon set (foreground/background layers) and a splash; the "J" logotype (`src/index.template.html`) scales cleanly as a foreground mark. Small, mechanical, do it with Gap 1.

## 6. Refined requirements for the Android release

Supersedes the ship plan's gap list where they conflict (notably #6 and #11 below).

1. **Build target.** Add a fourth build target, `play`, to `build.mjs` alongside server/app/demo (same `page()`/boot-file pattern as `src/boot-phone.ts` / `src/boot-demo.ts`). The Play target: registers **no service worker**, hides the server-connect, install-instructions, and API-key panels (N-5), and enforces the Pro gate (Req. 4). Web/PWA/server builds remain byte-for-byte what they are today in behavior.
2. **Capacitor wrap.** Capacitor project around the `play` bundle: signed AAB, current target SDK, adaptive icon + splash from the existing marks (U-5), `dataExtractionRules` + `fullBackupContent` with `allowBackup` decided **after** Req. 3 — job-search data must not silently ride an OS backup the user didn't choose.
3. **Storage durability decision (blocks Req. 2's backup config).** On-device test of IndexedDB persistence in the Capacitor build (install → data → app update → OS storage-pressure simulation → data intact), per N-3. If it fails any leg, move the store behind the existing `load()/save()` interface in `src/engine/store.ts` to a native-backed store before the closed track opens. Either outcome gets written into the plan.
4. **Billing.** Play Billing, one one-time Pro product; local receipt validation + restore-purchase after reinstall; entitlement enforced at `addJob()` in the Play target only. Billing state machine tests (locked / unlocked / restored / reinstalled) land with it (Gap 6).
5. **Pro gate (numbers are Jason's — see Decisions).** Free tier: full pipeline, matching, backup/restore, calendar export; cap on tracked applications (plan suggests 15–25; the count must include closed jobs or users will game it by closing — decide explicitly). Pro: unlimited applications. **Drive sync is NOT in the v1 Pro pitch** (Req. 6), so don't gate on it.
6. **Sync in v1: file backup only (recommendation; Jason decides — Gap 3/Decisions).** Ship v1 with JSON backup/restore as the cross-device story (it already works between phone and server builds and is fully tested). Drive sync returns in a fast follow once the WebView OAuth problem (Gap 3) is solved properly — natively, once, in the shared `gsync.ts`, mirrored to Daily Lift. The Data-tab sync panel is hidden in the Play target until then (the panel already hides itself when no client ID/mode applies — `syncPanel()` in `src/app.ts` — so this is configuration, not surgery).
7. **Restore × sync guard.** If sync is ever on in a build, restore must warn that the restored copy will overwrite synced data on other devices (N-1) before the replace confirm. (Moot for v1 under Req. 6; mandatory the day sync ships.)
8. **Native notifications.** LocalNotifications for follow-up dates and interview alerts (A-1), scheduled from the same reminder dates the .ics export uses (`src/engine/local.ts` calendar code). .ics/Google links stay as the desktop/server path.
9. **Touch pipeline.** Pointer-based card drag **or** a per-card Move-to menu (A-2), and the board hint text made mode/touch-accurate. Stage changes from the board must cost ≤2 taps on touch devices.
10. **Share-intent add + paste affordance.** Android share target prefilling the add form (A-3); one-tap clipboard paste into posting text with the matching hint (A-4).
11. **CI repair.** Add `tests.test_gsync` to the browser job in `.github/workflows/ci.yml` (G-1) and document its preview-build dependency in the test file (G-3). Sync-conflict tests assert the implemented rule: per-record LWW, tie → remote (D-2).
12. **Touch sizing + phone board pass.** ≥44 px targets for primary controls (U-1), small-text floor (U-3), and a ≤560 px board layout improvement (U-2) — all gated to phone widths so the desktop/server UI is untouched.
13. **Privacy + listing.** Hosted privacy policy naming all four egress paths exactly (Gap 4; reduced to two — Calendar links and, if kept, wording suggestions — under Req. 6 and N-5); data-safety answers generated from the final Play build, not the PWA; listing copy uses the eval number as measured (80%, zero false matches, held-out) or not at all; no "AI-powered" claims. Check the Play name "JobLedger" for collisions at pickup (carried over from the plan).
14. **On-device QA (Fold).** Cover screen + unfolded passes, install/upgrade/uninstall-reinstall with data intact, backup/restore drill, TalkBack pass on board + job views (U-4), and the Req. 3 storage drill — all before the closed track.
15. **Closed track.** Recruit from job-search communities per the plan; the 121-test suite stays green throughout, and any packaging change that breaks it stops the line (carried over).

## 7. Open decisions for Jason

1. **Drive sync in v1?** — *Recommendation: No (Req. 6).* The OAuth-in-WebView problem (Gap 3) makes it the most expensive item on the list, backup/restore already covers the cross-device need honestly, and sync can land as a fast follow. Choosing yes re-sequences the whole release around native auth work shared with Daily Lift.
2. **Pro gate shape:** free application cap (15 / 20 / 25?) and whether closed jobs count against it. — *Recommendation: 20, closed jobs counted* (a search's history is the product's memory; exempting closed jobs makes the cap a fiction users route around in one tap). Is matching free or Pro? — *Recommendation: free.* Matching is the differentiator that has to be *experienced* to sell the app; gating it hides the best feature behind the paywall. Gate on volume (cap) instead.
3. **Pro price point** inside the plan's $9.99–$14.99. — *Recommendation: $12.99* — mid-point, still "less than one month of Teal, forever," and leaves headroom for a launch sale at $9.99 without repricing the product.
4. **Storage store for the Play build:** accept IndexedDB after the Req. 3 drill, or pre-emptively move to a native-backed store? — *Recommendation: run the drill first; decide on evidence.* The interface isolation (`src/engine/store.ts`) makes either path cheap, and Daily Lift's on-device backup lessons transfer.
5. **Wording suggestions (BYO Anthropic key) in the Play build?** — *Recommendation: leave it out of v1* (N-5). It complicates the data-safety story and review for a feature almost no Play user will ever configure; the server build keeps it for power users.
6. **Listing name:** plain "JobLedger" — collision check at pickup (carried from the plan, still open).

---

*Sources: all findings cite files in `jasonzawacki-arch/jobledger` @ main as of 2026-10-20; test/build results are from local execution of that tree the same day. The ship plan (`jobledger-android.md`) and brainstorm remain the strategy documents; this report is the engineering refinement layer beneath them.*

---

**Jason's response (2026-10-20):** Findings and suggestions approved. Pricing approved as recommended — Pro $12.99 one-time (room for a $9.99 launch sale), free tier capped at 20 applications (closed jobs counted), job matching stays free.
- Display name (Jason, 2026-10-20): brand/repo stays "JobLedger"; the Play Store display name will be "Job Ledger" (two words, better search tokens/readability). The pending collision check must test both spellings.
- Repo visibility (Jason, 2026-10-20): stays PUBLIC for now (portfolio asset + free Actions minutes). Muse flips it to private when the store-build phase begins (Play Billing wiring / closed-track prep) — Muse's switch to make, no need to ask first.

## Decisions recorded (Jason, 2026-10-21)



- **JobLedger v1 ships WITHOUT Drive sync.** Sync is a fast-follow behind the Capacitor/native-auth build (the same Android work billing needs). The shipped privacy policy already states no Drive sync in v1, so no rework is owed. (§6 item 6 closed as a decision.)
- **JobLedger restore behavior: warn + reconcile only, permanently.** No destructive "replace the synced copy with this backup" path will be built. Restore keeps the shipped behavior from PR #10: warn when sync is on, then per-record reconcile (newer wins).

## Addendum (2026-10-22) — In-app update prompt
All apps (Jason, 2026-10-22): a built-in update prompt keyed off the app's GitHub Releases feed. Updatability is a signing discipline: the same upload key signs every build of the app forever, and versionCode increases monotonically (the build pipeline owns the increment). Play-installed builds defer to Play's updater (detect installer); the in-app check serves sideload/GitHub-distributed builds: check on launch at most daily, compare against the latest GitHub Release, prompt with release notes, hand off to the system installer on tap. Fail silent when offline.
Pattern reference (Jason, 2026-10-22): Nuvio's banner — a slim top banner inside the app: incoming version string (e.g. "0.6.3-beta") + "Update available", an info button that opens the release notes, an Update button, and a dismiss (X). Non-blocking, no modal. Dismissing snoozes that version (no re-prompt for the same version; a newer version prompts again).
Scope clarification (Jason, 2026-10-22): Play supersedes this wherever Play distributes the build (including Play test tracks). The banner's real job is the beta channel distributed outside Play — sideloaded and GitHub-distributed builds, which have no other updater. Channel rule: beta builds follow GitHub pre-releases; stable builds follow stable releases only.

## Addendum (2026-12-01) — Haptics standard (RB-1)

Haptics are a portfolio-wide design standard (Jason, 2026-11-24). This section states the vocabulary as the **normative standard for JobLedger**. It binds every future build and audit. Item #115 bound the standard to the shipped code: the helper and call sites are listed under **Binding** below.

**H-1 — vocabulary.**
1. Confirm-type feedback on primary confirms.
2. Light ticks on steppers.
3. No haptics on passive reading surfaces.

**H-2 — primary confirm surfaces:**
- Add an application: submit of `jobForm()` (section 4, "Add an application"), and the share-intent add (Req. 10).
- "Contacted today" in `contactsPanel()` (A-6).
- Saving a follow-up date in job view (section 4, "Follow-up tracking").
- Closing a job; the delete confirmation.
- Add interview; add prep item.
- The final confirm of the two-step restore in `dataView()` (N-1, Req. 7).
- Play Billing: one-time Pro purchase and restore-purchase success (Req. 4).

**H-3 — stepper surfaces (light tick):**
- The stage track in `jobView()` (section 4, "Pipeline view": `aria-pressed` stage steps).
- The per-card Move-to menu / touch stage move on the board (A-2, Req. 9).
- "+1 week follow-up" (A-6, `contactsPanel()`).

**H-4 — passive reading surfaces (no haptics):** board and stage strip as read, empty states (section 4), job-view history/notes/match results/email draft, Pulse (`pulseView()`), People/Interviews/Prep lists as read, tab switching, scrolling, search typing.

**H-5 — accessibility.** Haptics are never the only signal for an outcome; each keeps its visual/ARIA-live equivalent (U-4), and an OS-level haptics-off setting is honored.

**Binding (item #115).** The helper is `haptic(kind)` in `src/util.ts` — it calls `navigator.vibrate` (20 ms for `confirm`, 10 ms for `tick`), silently no-ops when the device has no vibrator, and no-ops under `prefers-reduced-motion: reduce` (H-5: haptics are never the only signal). Call sites wired in `src/app.ts` today:
- H-2 `haptic('confirm')`: job save (add form and edit form submit), the delete confirmation (`data-delete-yes`), and a follow-up date being set (`data-fu` change with a value).
- H-3 `haptic('tick')`: every stage move, both the stage track (`data-stage`) and the per-card Move menu (`data-move-to`) — both route through `moveTo()`, so there is one call site.
- Tab switching, scrolling, search typing, and passive reads are untouched (H-4); `tests/test_phone.py::test_haptics_fire_only_on_confirms_and_steppers` pins it by stubbing `navigator.vibrate`.

The H-2/H-3 lists are the checklist for the later call-site audit; the surfaces not yet bound (Contacted today, close, add interview, add prep item, restore, Billing, "+1 week follow-up") still owe a call site per that audit.

## Addendum (2026-12-03) — Phone small-text floor (U-3, Req. 12; item #136)

Section 5's U-3 is now a binding, test-enforced rule, not a suggestion. At 560px and below no visible label may compute under **12px** and no hint under **13px**; desktop widths are unchanged.

Enforced in `src/style.css` by the trailing `@media (max-width: 560px)` block. It sits at the very end of the stylesheet on purpose: a media query carries no extra specificity, so the floor rules placed earlier lost the cascade to base rules declared after them — `.wk small` stayed at 10.5px and `.tl .kind` at 11.5px on the phone while the source read "fixed". Written last, each floor wins over its base rule. `tests/test_flat_surfaces.py` resolves the cascade (specificity, then source order) over that block and fails if any label or hint rule drops below the floor, and `tests/test_phone.py` checks the computed sizes and that nothing clips at 390px in the Pulse week strip and the job timeline.
