# JobLedger - Review Backlog

Claim board for the Wak Dev Runner lanes. Created 2026-11-28 by the coordinator to carry the WDS design action plan items as claimable work; this repo had no board file before this filing.

### RB-2: Proven defect: TypeScript twin of the resume matcher is missing the PHRASES entries the Python matcher carries (phone/server parity)
- Status: open | Owner: — | Severity: P1 | Found by: Coordinator (release census), 2026-11-29
- Source: proven defect from testing (source 2) — the 2026-11-28 Qwen3-Coder pilot fixed the Python resume matcher end to end and was graded REQUEST CHANGES for exactly this omission: the TypeScript twin never got its phrase entries, so the phone matcher scores the pair 0.5 where the server scores a match (~/memory/people/qwen.md; named open defect in the 2026-11-29 app standards deep dive, JobLedger section). The graded pilot run is the executed reproduction.
- Where: the TypeScript twin of the resume matcher (the PHRASES table), against the Python matcher's 2026-11-28 entries.
- Problem: phone and server disagree on a resume match — a live parity defect in the surface the Pixel suite section H tests.
- Acceptance:
  - Every PHRASES entry added to the Python matcher on 2026-11-28 exists identically in the TypeScript twin.
  - A parity test runs the same phrase pair through both matchers and asserts equal scores (a match, not 0.5), and it passes.
  - No other matcher behavior changes; the existing matcher test suites on both sides stay green.

### RB-1: WDS Step 6: first inheritance proof, JobLedger on WDS tokens and haptics
- Status: open | Owner: none | Severity: P2 | Filed by: Coordinator (design dive action plan filing) 2026-11-28 | Class: design system, WDS rollout step 6, JobLedger design debt fix (audit)
- Where: JobLedger build and brief. This board is created by this filing: the jobledger repo had no REVIEW_BACKLOG.md before it.
- Consuming apps: JobLedger (per-app step on its own board); the proof is cited by every later app adoption.
- Deliverable: A JobLedger build whose theme is generated from tokens.json (indigo seed), whose primary confirms fire the bound haptic tokens per its brief, and whose brief is rewritten as a delta on DESIGN.md with standards inherited by reference. This closes JobLedger's audit debt (haptics in code, never in the brief; playbook section 7, JobLedger row).
- Playbook rules: Playbook section 7 JobLedger row, 1.5 (haptics vocabulary and binding audit), 5.2 (inheritance by reference), acceptance checklist section 6 Phone items 1 to 14.
- Depends on: Steps 1, 2, 3 (filed on the daily-app board as shared foundation items). Rides JobLedger's next build cycle; if no JobLedger build is queued when Steps 1 to 3 land, it stands alone as one small build.
- Acceptance: Benchmark (design action plan step 6, verbatim): three numbers from the delivered build. (a) Raw value grep over JobLedger source: 0 raw hex, 0 raw dp outside the generated theme. (b) Haptic binding audit: every primary confirm in the screen inventory fires its token, 0 unbound, verified by code audit plus one device pass on the Pixel. (c) Acceptance checklist (playbook section 6, Phone items 1 to 14) scored from device screenshots: 14 of 14.

