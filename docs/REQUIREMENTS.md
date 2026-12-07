# JobLedger requirements

Status: GOVERNING. Created 2026-12-07 (issue #878, from the Maren audit of 2026-12-05). This file sets what JobLedger must do. It governs over the plans and reviews it cites: `BRIEF.md`, `docs/SPEC.md`, `docs/design/jobledger-android.md` and `docs/design/jobledger-review-and-requirements.md` describe the app and the earlier plans, and where they conflict with this file, this file wins. Design rules that serve these requirements are in `docs/DESIGN.md`.

**How to read this file.** Each requirement names its source in brackets: a ruling (with the date and who ruled), or a document that Jason approved. A requirement with no ruling behind it is marked *(pending Jason's confirmation)* and is not binding until confirmed (section 5).

## 1. Product requirements

- **R-1. Local-first, no account.** All job data is stored on the user's device. No account, no vendor server holds job data. Optional sync goes only to the user's own Google Drive. [BRIEF.md "Where JobLedger deliberately differs"]
- **R-2. Fast add.** Adding a job takes one tap to an inline form where only Company and Title are required. A posting link or pasted posting text pre-fills the rest. [BRIEF.md "What JobLedger must match"; DESIGN.md section 2]
- **R-3. Pipeline at a glance.** Five stages (Saved, Applied, Screen, Interview, Offer) with counts always visible. Closed jobs sit behind an explicit toggle. [DESIGN.md section 2]
- **R-4. Touch stage moves.** On touch devices a stage change costs at most 2 taps. Drag-and-drop is never the only way to move a job. [SPEC Req. 9]
- **R-5. Tracking.** Per-job contacts and "Contacted today", notes, history, interviews, prep checklist, follow-up dates with reminders, and search and filter across applications. [BRIEF.md "What JobLedger must match"; SPEC section 4]
- **R-6. Matching, honestly quoted.** Job-fit matching is free. The eval is quoted as measured (80% match accuracy, zero false matches, held-out) or not at all. Each requirement match shows the supporting resume line. [BRIEF.md "Pricing" and copy rules; Jason's response to the review, 2026-10-20 (matching stays free); DESIGN.md W7]
- **R-7. Fill-from-link.** The phone build fetches and pre-fills from a posting link without a server. The server-assisted version is a desktop or self-host extra and is not a Play feature. [BRIEF.md "What carries over unchanged"]
- **R-8. Backup and restore, free.** JSON backup and restore are in the free tier. Restore sits behind a two-step confirm that names the job count. Restore only warns and reconciles per record (newer change wins); it never replaces the synced copy destructively. [review §1 and Decisions 2026-10-21; DESIGN.md section 2]
- **R-9. Calendar export, free.** .ics and Google Calendar reminder links are in the free tier. They are the desktop and server path for reminders. [review §6 Req. 5 and Req. 8]
- **R-10. Desktop capture companion.** The bookmarklet-to-own-device handoff is in v1 scope. Capture hands the posting to the user's own device, never to a vendor server. [Decision 2026-10-22, review header]
- **R-11. Honest copy.** No "AI-powered" language and no inflated matching claims. Data-stays-on-device wording is accurate for the build it ships in. [BRIEF.md copy rules; DESIGN.md section 2]
- **R-12. Demo build.** The demo build stays fully usable with no sync, as the web and portfolio demo. [BRIEF.md "What carries over unchanged"; "Drive sync" rule]

**Out of scope.** No accounts or backend, no multi-user, no teams, no B2B or white-label, no auto-apply, no job-board aggregation or scraping, no resume builder, no subscription pricing ever, no iOS in the current plan. [BRIEF.md "Explicitly out of scope"; "Pricing"]

## 2. Pricing, tiers and sync

- **R-13. One-time Pro, no subscription.** Pro is a single one-time purchase: $9.99 at launch, $12.99 list. [Decision log 2026-12-02; Jason's response to the review, 2026-10-20]
- **R-14. Free tier.** Full pipeline, matching, backup and restore, calendar export and the demo are free. The free tier caps tracked applications at 20, with closed jobs counted, so closing a job does not free a slot. [Jason's response to the review, 2026-10-20. Note the 15 to 25 range in the Decision log 2026-12-02; see section 5]
- **R-15. Pro.** Unlimited tracked applications. Pro is not a paywall on export, backup or matching. [Jason's response to the review, 2026-10-20; review §6 Req. 5]
- **R-16. Drive sync is not in v1.** v1 is file backup and restore only. Drive sync returns as a fast follow once it can be built properly on the Android release (R-A8). Drive sync is not part of the Pro pitch in v1. [Decision 2026-10-21; Decision log 2026-12-02]
- **R-17. Sync rule, when sync ships.** Per-record last-writer-wins, with ties going to the remote copy (`mergeItems()` in `src/engine/gsync.ts`). Confirmation is open (section 5). [review D-2]

## 3. Android release: a native app

- **R-A1. Native app.** The Android release is a native app. It is not a WebView wrap of the TypeScript SPA. The WebView storage, WebView OAuth and Capacitor steps in the earlier plans are superseded. [Maren audit 2026-12-05, citing Jason's settled ruling; the ruling text is not in this repo and must be confirmed. See section 5]
- **R-A2. Play build surface.** The Play build has no service worker. It hides the server-connect, install-instructions and API-key panels, and enforces the Pro gate. The Drive sync panel is hidden until R-16 changes. [review N-4, N-5, Req. 1 and Req. 6; these hold regardless of how the native shell is built]
- **R-A3. Storage durability.** Job data on the device survives app install, app update and OS storage pressure. This is verified on a real device before the closed track opens, not assumed. If the store fails, it moves behind the existing `load()/save()` interface to a native-backed store. [review N-3 and Req. 3]
- **R-A4. Backup config is deliberate.** Job-search data does not silently ride an OS backup the user did not choose. The backup setting is set on purpose and checked in the built artifact. [BRIEF.md gap #1; review Req. 2]
- **R-A5. Billing.** One one-time Pro product through the Play billing system. Local receipt validation. Restore purchase works after reinstall. Tests cover the locked, unlocked, restored and reinstalled states. [BRIEF.md gap #2; review Req. 4 and Gap 6]
- **R-A6. Native notifications.** Follow-up dates and interview alerts are delivered as native notifications, scheduled from the same dates the .ics export uses. [review A-1 and Req. 8]
- **R-A7. Share-intent add.** The Android share action can send a posting URL or text into a pre-filled add form. [review A-3 and Req. 10; SPEC Req. 10]
- **R-A8. Sync auth.** Drive sync on Android needs a native-appropriate sign-in approach. The approach is decided when sync is scheduled, not before. [review Gap 3 and Req. 6, reframed for a native app; pending Jason's decision]
- **R-A9. Accessibility carries over.** The accessibility features in SPEC U-4 are kept in the native build, with a TalkBack pass on the board and job views. [SPEC U-4]
- **R-A10. Icon and splash.** A proper adaptive icon set and a splash. [SPEC U-5]
- **R-A11. Touch sizing and phone board.** Phone targets at least 44 px (48 px for new controls), text floors (SPEC U-3), and a board layout for widths of 560 px and below. [SPEC U-1 to U-3; DESIGN.md section 2]
- **R-A12. Listing and privacy.** A hosted privacy policy names every egress path the final build has. Data-safety answers come from the final Android build, not the PWA. Listing copy follows R-11. [BRIEF.md gap #4; review Req. 13]
- **R-A13. On-device QA.** On Jason's Fold: cover screen and unfolded passes; install, upgrade and uninstall-reinstall with data intact; a backup and restore drill; the R-A3 storage drill; the R-A9 TalkBack pass. All before the closed track. [BRIEF.md gap #1 and pickup checklist; review Req. 14]
- **R-A14. Test suite stays green.** The existing test suite stays green through the Android work. A packaging change that breaks it stops the line. [BRIEF.md gap #6; review Req. 15]
- **R-A15. Update prompt.** Play-installed builds defer to Play's updater. Sideloaded and GitHub-distributed builds get an in-app update banner keyed off GitHub Releases, following the beta and stable channel rule. [Addendum 2026-10-22, all apps]

## 4. Quality bar

- **R-18. Ship gate.** JobLedger ships only when Jason would be happy to use it himself. Each core flow is judged for taps, touch targets, empty and error states, one-hand use and visual polish. [Decision log 2026-12-02; DESIGN.md section 3 and checklist item 11]
- **R-19. Accessibility floor.** The SPEC U-4 features are not regressed by any change. [SPEC U-4; DESIGN.md section 5]
- **R-20. Haptics.** Haptics use only the portfolio vocabulary (`tapLight`, `confirmSuccess`, `selectionTick`, `warn`, `toggle`) on the surfaces listed in the SPEC haptics addendum. Haptics never appear on passive reading surfaces, and each has a visual or ARIA-live equivalent. [BRIEF.md Haptics section; SPEC H-1 to H-5; Decision log 2026-12-02]

## 5. Open decisions (need Jason)

1. **Native ruling source (R-A1).** The repo still records the Capacitor and native-auth path as decided: BRIEF.md gap #1 and pickup step 4, and the Decisions of 2026-10-21 ("the Capacitor/native-auth build"). The Maren audit cites a native-app ruling. Confirm the ruling and its date, and record it here. (Recommendation: treat R-A1 as the ruling and update the Capacitor references, as this file does.)
2. **Native stack for the Android app.** R-A1 does not pick a stack. Choose it before R-A3 starts. (Recommendation: decide after the R-A3 storage drill, on its evidence.)
3. **Free-tier cap.** Jason's 2026-10-20 response sets 20, closed jobs counted. The Decision log entry of 2026-12-02 says "15 to 25". Confirm 20. (Recommendation: 20.)
4. **Display name.** The Decision log (2026-12-02) names the public name Roleboard, pending a trademark check. The review (2026-10-20) has the Play display name as "Job Ledger". The collision check must cover the name Jason chooses. (Recommendation: hold the Play listing name until the Roleboard check completes.)
5. **Restore re-timestamps records.** `Tracker.saved()` in `src/engine/phone-sync.ts` stamps every differing record with the current time on restore, which can resurrect deleted records. Fix it, or accept it and say so in the restore confirm. (Recommendation: fix before the next restore-path change.)
6. **Sync tie rule (R-17).** Confirm per-record LWW with ties to the remote copy. (Recommendation: confirm.)
7. **Pending design checklist items.** Items 1, 6 and 10 of the UI PR checklist in `docs/DESIGN.md` are marked pending. Confirm or retire them.
