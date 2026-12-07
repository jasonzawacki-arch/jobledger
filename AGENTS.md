# AGENTS.md - JobLedger

JobLedger is a local-first job application tracker (TypeScript SPA with an optional Python server). Read `BRIEF.md` and `docs/SPEC.md` for scope and requirements. Lane and review rules live in the ops repo's CLAUDE.md; the old per-reviewer charters are retired.

## Claim, PR and review

- Work one backlog item per session, on the branch the runner gives you; the runner owns the queue and sequencing.
- Open a PR for the item, and post the author self-review comment (marker `Author self-review`) naming the final head SHA before the PR is treated as done.
- An independent review runs on the PR; the verdict and the merge follow the ops repo's CLAUDE.md, not any charter file in this repo.
- Do not route work or review to `CHATGPT.md`, `GROK.md`, `COPILOT.md` or `GEMINI.md`; they are retired.

## Design

Before any UI work, read `docs/DESIGN.md`; every UI PR must pass its UI PR checklist.
docs/DESIGN.md is the canonical design entry point: builders and reviewers read it first; new design decisions go into DESIGN.md, not new loose files.
