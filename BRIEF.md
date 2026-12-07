# JobLedger — Android Productize-and-Ship Plan

> **Superseded in part (2026-12-07, issue #878):** `docs/REQUIREMENTS.md` governs. The Android release is a native app (R-A1), so the Capacitor-wrap steps in "Android packaging", "Pickup checklist" step 4 and the WebView notes are superseded. The rest of this brief stays as the product context it was written as.

> The JobLedger brief, committed to the repo on 2026-12-01 from the workspace app-plans document (jobledger-android.md) so it is reachable from build sessions. Content unchanged from the source.

**Status: planned 2026-10-20, not started. Slot: #1 after Daily Lift beta.**

This is **not** a build-from-scratch plan. JobLedger already exists and works. This plan is the gap list between "working product Jason uses" and "listed on the Play Store, charging money."

## What exists today (verified facts, not aspirations)

- Local-first job application tracker: TypeScript SPA + optional Python/Starlette backend, SQLite.
- Public repo: `jasonzawacki-arch/jobledger`. It is on Jason's resume and LinkedIn Featured.
- **103 tests**, all passing at last check.
- Job-fit matching with a held-out eval: **80% match accuracy with zero false matches** on the held-out set. That eval harness is a real asset — keep it, quote it honestly, never inflate it.
- A **self-contained TypeScript phone build already exists**: all data on phone storage, no Python needed on-device. Google Drive sync is live in the phone build via Jason's own OAuth client ID (opt-in). The demo build ships without sync and stays fully usable.
- Fill-from-link import (paste a job posting link, get a pre-filled application entry) exists; the full version uses the optional Python server.

## Market baseline: Teal

Teal is the strongest incumbent in job-application tracking and the reference product.

- **Teal's baseline feature set:** Kanban-style application tracker, job saver (browser extension), resume builder, job-description matching/keywords, contacts, reminders, and funnel analytics — cloud-based, account required, aggressive subscription pricing.
- **What JobLedger must match to be credible:** fast add-a-job (paste a link, minimal typing), a stage pipeline that is obvious at a glance, per-job contacts and notes, follow-up reminders, and search/filter across applications. A tracker that is slower than a spreadsheet loses.
- **Where JobLedger deliberately differs:**
  - **Local-first, no account.** Your job search — including the fact that you're searching while employed — never sits on a vendor's server. Optional sync goes to *your own* Google Drive.
  - **One-time pricing** vs. Teal's subscription (see Pricing).
  - **Matching honesty:** the eval is held-out and the number is published as measured (80%, zero false matches), not marketed as magic.
  - No resume builder, no job board. JobLedger tracks *your* search; it doesn't try to be the whole job-search industry.

## Gap list to a Play Store release

### 1. Android packaging
- Wrap the existing phone build with Capacitor (same playbook as Daily Lift's Android build): signed AAB, current target SDK, adaptive icon, splash.
- Backup config decision, same as Daily Lift's RB-085: `dataExtractionRules` + `fullBackupContent`, `allowBackup` set deliberately, verified in the built artifact — job-search data is exactly the kind of thing that should not silently ride an OS backup the user didn't choose. Verify, don't assume.
- On-device pass on Jason's Fold: cover screen and unfolded, install/upgrade/uninstall-reinstall, data intact after upgrade.

### 2. Billing (one-time Pro unlock)
- Play Billing for a single one-time Pro product. Local receipt validation, restore-purchase flow that works after reinstall.
- Known accepted stance (same as Daily Lift): local-only validation can leak (reinstall tricks etc.). That is an accepted cost of no-backend, not a bug to engineer around with a server.
- **Pro gate — Jason decides.** Recommended default: free tier tracks up to a real, usable number of applications (enough for a genuine light search, e.g. 15–25) with the full pipeline; Pro unlocks unlimited applications, job-fit matching, and Drive sync. The gate must not cripple the free tier into a demo — the Daily Lift lesson applies: free is the hook, Pro is what opens the wallet.

### 3. Google Drive sync in the Play build — Jason decides
- The phone build already has Drive sync via Jason's personal OAuth client ID. Shipping that in a public listing has real costs: Google OAuth verification/branding review for the app, and the listing's data-safety answers get more complicated.
- Option A (recommended for v1): ship with sync **on but opt-in**, do the OAuth verification work once, and declare it accurately. Sync is a genuine differentiator vs. Teal's lock-in.
- Option B: v1 is file export/import only (JSON), sync lands in a fast follow. Lower review burden, weaker story.
- Either way: the demo/no-sync build proves the app is fully usable without it. Never make sync load-bearing.

### 4. Privacy policy + store listing
- Hosted privacy policy page (the daily-lift-site pattern works): states plainly — data stored on-device; if you enable Drive sync, your data goes to your own Google Drive; no analytics, no ads, no third-party sharing.
- Data safety section answered to match the build exactly (sync on/off changes the answers — finalize after gap #3 is decided).
- Listing assets: phone screenshots of the pipeline, matching, and job detail; short description leads with privacy + one-time price; category Business/Productivity; content rating expected Everyone.
- Copy rules: no inflated matching claims (the eval number or nothing), no "AI-powered" fluff.

### 5. Closed testing
- Run a closed track before production even if the account-level production gate was already cleared by Daily Lift — real-device QA is the point, not just the rule. Verify Google's *current* per-app testing requirement at pickup time; policy in this area has moved before.
- Recruit from the same channels as Daily Lift (Reddit job-search communities are the natural pool here — and the recruiting post is itself distribution; see Risks).

### 6. Test/QA gaps
- The 103-test suite stays green throughout; packaging changes that break it stop the line.
- New tests needed: billing state machine (locked/unlocked/restore), free-tier limit enforcement, upgrade-with-existing-data, Drive sync conflict behavior (last-writer-wins per field, per Jason's Daily Lift sync decision — apply the same rule here).
- Backup/restore drill on-device before the closed track opens.

## What carries over unchanged

- Core tracker: applications, pipeline stages, contacts, notes, reminders.
- Fill-from-link import (phone-build capability as it exists today; the Python-server-assisted version stays a desktop/self-host extra, not a Play feature).
- The matching engine and its eval harness.
- Drive sync implementation (subject to gap #3's ship decision).
- The demo build (still useful as the web/portfolio demo).

## Explicitly out of scope

- No backend accounts, no multi-user, no teams.
- No B2B / white-label (career coaches, outplacement firms, university career centers). That's a sales motion, not an app feature; revisit only if a buyer appears uninvited.
- No auto-apply, no job-board aggregation or scraping, no resume builder.
- No subscription pricing, ever, for this app (see Pricing).
- No iOS in this plan.

## Pricing

Job searching is **episodic**: an active search runs roughly 2–4 months, then the need stops — often abruptly, the day an offer lands. A subscription charges people for a thing they just stopped needing and generates the category's worst reviews ("forgot to cancel during my search"). One-time pricing fits the use pattern honestly: pay once, use it for this search and the next one.

- Proposed Pro price: **$9.99–$14.99 one-time** — Jason picks the point. Reference: Teal's subscription costs more than that in its first month or two; Huntr is ~$40/mo. The pitch writes itself: "less than one month of the other guys, forever."
- Career-capital note: JobLedger has already paid for itself once (resume, LinkedIn, portfolio). Play revenue is upside, not the justification — don't let revenue anxiety creep the scope toward Teal-clone features.

## Risks

- **Distribution is the category killer.** This is the brainstorm's kill reason and it stays on top: incumbents spend on SEO and ads; indie trackers mostly die of invisibility, not bad features. Mitigation is channel timing (layoff-wave moments, job-search subreddits) and the privacy angle — not more features.
- **Episodic churn caps lifetime value** by design; one-time pricing accepts this instead of fighting it.
- **Free competition:** Simplify (free, venture-backed), LinkedIn's built-in tracker, and spreadsheets. The answer is privacy + matching + price honesty, not feature count.
- **OAuth review friction** if sync ships (gap #3) — schedule it early; it's a queue you wait in, not work you control.
- **Scope creep toward Teal.** Every "Teal also has X" is suspect by default. The must-match list in the baseline section is the ceiling, not the floor.

## Open questions (Jason decides)

1. Drive sync in v1: Option A (on, opt-in, do the OAuth verification) or Option B (file-only v1)?
2. Pro gate: free application cap, and is matching Pro or free?
3. Pro price point inside $9.99–$14.99.
4. Listing name: plain "JobLedger" — check Play Store name collisions at pickup.

## Pickup checklist

1. Re-read this plan and the repo README; run the 103-test suite and confirm green on a clean checkout.
2. Confirm decisions on Open Questions 1–3 with Jason before touching billing or sync code.
3. Build the phone bundle from the existing phone build; confirm the demo (no-sync) variant still builds separately.
4. Capacitor-wrap the phone build; signed AAB; verify backup config in the artifact (gap #1).
5. On-device install on the Fold; run the upgrade-with-data and backup/restore drills.
6. Implement Play Billing (one-time Pro), the gate from decision #2, and restore-purchase; add the billing/gate tests.
7. If Option A: submit OAuth verification; write the privacy policy to match the final sync behavior.
8. Write the privacy policy page and the store listing; capture screenshots from the real build.
9. Open the closed track; recruit testers; fix what real devices find.
10. Production submission with the data-safety section matching the shipped build exactly.

## Haptics (portfolio design standard, Jason 2026-11-24)

Haptics are a portfolio-wide design standard, and this section states the vocabulary as the **normative standard for JobLedger**. It is a to-be-bound standard: it binds every future build and audit of this app. It does **not** claim that haptic calls exist in the code today (they do not); a call-site binding item follows once haptic calls land.

**Vocabulary** (the portfolio vocabulary, Decision log 2026-12-02: `tapLight`, `confirmSuccess` and `selectionTick` canonical, plus `warn` and `toggle`)
- **Confirm-type feedback** (`confirmSuccess`) on primary confirms: the action the user deliberately commits.
- **Light ticks** (`selectionTick`) on steppers: stepwise controls that move a value one notch at a time.
- **`tapLight`** is canonical. Which surfaces use it is not yet specified (pending Jason's confirmation). `warn` and `toggle` are used where needed.
- **No haptics on passive reading surfaces.**

**Primary confirm surfaces (confirm-type feedback applies)**
- Add job: submitting the inline add-job form (Board > Add job), including a job added through the share-intent add.
- Contacted today (People panel in job view).
- Saving a follow-up date in job view.
- Closing a job, and the delete confirmation on a job.
- Add interview (Interviews panel) and adding a prep item.
- Restore from backup: the final confirm of the two-step restore on the Data tab.
- Entering Pro: the one-time Play Billing purchase and restore-purchase success.

**Stepper surfaces (light tick applies)**
- The stage track in job view (one tick per stage step).
- The per-card Move-to stage control on the board (touch pipeline, once built).
- "+1 week follow-up" in job view (each press nudges the date one notch).

**Passive reading surfaces (no haptics)**
- The board and stage strip as read; column empties and the first-run empty state.
- Job view reading content: history timeline, notes, match results, email draft preview.
- Pulse dashboard.
- People, Interviews and Prep lists as read.
- Tab switching, scrolling and search typing.

The surface lists above are the checklist for the later call-site audit.
