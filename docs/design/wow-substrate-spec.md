# Wow Substrate Spec (pointer)

The Wow Substrate Spec v1.2 (portfolio doctrine: W-MOTION, W-HAPTIC, W-TYPE, W-COLOR, W-PAINT, W-COMPLETE, W-SOUND, W-OBJECT) is maintained in one place, the Daily Lift repo, so the copies cannot drift: `docs/design/wow-substrate-spec.md` in https://github.com/jasonzawacki-arch/daily-app (on main once daily-app PR #4244 merges; until then branch `design-constraints`). This file does not copy it.

What a builder in this repo needs from W-HAPTIC (amended by Jason, 2026-12-02), restated:

| Token | Meaning | Android constant |
|---|---|---|
| `tapLight` | A control registered the tap (meaningful taps only) | light impact |
| `confirmSuccess` | A check-off or consequential save landed | `CONFIRM` |
| `selectionTick` | A value changed while scrubbing or stepping | `SEGMENT_TICK` / `CLOCK_TICK` |
| `warn` | A rejected action | `REJECT` |
| `toggle` | A switch or checkbox turned on or off | `TOGGLE_ON` / `TOGGLE_OFF` |

Rules: one haptic per user action; only after the action succeeds (`warn` after a rejection); never on scroll, passive display, data arrival, screen open or a start; nothing outside these five tokens ships.
