# DESIGN.md
## Wak Design System (WDS), version 1.0, living document

Published 2026-11-29 under RB-10043 (WDS Step 1, design action plan step 1), seeded from the Portfolio Design Playbook of 2026-11-28. This is the living document every lane brief cites: the ethos (playbook section 0 and 1.6), the token rules (section 1), the component and pattern specs (section 2), the haptic and motion bindings (sections 1.4 and 1.5), and the divergence budget rule (section 2.3). The machine readable half of this artefact is tokens.json in this folder (W3C format, three tiers, per app theme blocks, per profile overrides). Sections 0, 1, and 2 below are the playbook text carried verbatim as the living text; later playbook sections (profiles, conflicts, reuse mechanics, acceptance checklist, per app table) are incorporated by reference to the playbook until their own rollout steps fold them in.

## 0. The signature verdict

**One shared foundation, per category divergence. The signature is a set of habits, not a look.** [L3 2.3]

* Name of the system: Wak Design System (WDS). [L3 1]
* Name of the ethos: **Calm Precision**. It extends the existing Regimen calm, glanceable ethos rather than replacing it. [L3 3]
* Definition, one line, used verbatim in every brief: **Calm, glanceable, number first.** [L1 signature paragraph]

What the definition means in practice: every app opens on today and on the one number or state the user came for, in large emphasized type, above a short list of contained cards in a fixed order. Chrome stays quiet and neutral; color is spent on data, progress, and the single primary action. [L1 signature paragraph]

Three layers, and nothing outside them may vary: [L3 2.3]

1. **Foundation** (identical in every app, no exceptions): token structure and scales, component behaviour and states, motion, haptic vocabulary, content voice, accessibility floors, store templates, the habits in section 1.6.
2. **Theme** (per app, token values only): one seed accent colour, surface warmth or coolness, density mode, hero imagery. Changing a theme never changes a component.
3. **Context profile** (per form factor): Phone, Glance (widgets and ambient), TV. A profile overrides only type size floors, target size, focus treatment, and spacing density, through tokens.

Why not one identical style: the portfolio spans glanceable ambient, focused logging, data reading, and 10 foot TV, and the governing constraints conflict at the level of numbers (type size, focus treatment, density), not taste. [L3 2.1] Why not seven independent styles: independence is the current default and its cost is measured: standards dropped per app, haptics present in one app's code but absent from another's spec, a first screen shipped with broken copy layout because no shared first screen check existed. [L3 2.2]

## 1. Foundation tokens

### 1.1 Colour

* Components consume semantic roles, never raw values or hex. This is the single highest value rule in the system. [L3 1.3, Fluent 2 alias rule] A raw hex or raw dp value outside the generated theme is a defect, enforced by a lint or grep acceptance check. [L3 9.2]
* Role set is the Material 3 set, so native apps map one to one onto MaterialTheme.colorScheme: primary, onPrimary, primaryContainer, onPrimaryContainer, secondary, tertiary, surface, onSurface, surfaceVariant, surfaceContainerLow, surfaceContainer, surfaceContainerHigh, outline, outlineVariant, error, onError, success, warning. [L3 4.1] [L1 7.1]
* One seed colour per app generates the full light and dark scheme as tonal palettes. The seed is the only per app colour decision. [L1 7.1] Seeds and their decision status are in the per app table, section 7.
* Chrome is neutral; saturated colour appears in exactly three places: the primary action, progress and chart data, and small category markers. A screen with more than three saturated elements outside charts fails review. [L1 7.2]
* Semantic colour is fixed portfolio wide and never repurposed: overdue is amber and factual, never red; the error role is reserved for a genuine error or a clinically out of range result. [L1 7.3]
* Contrast floor: 4.5 to 1 for text. [L3 4.1] Both themes are generated from the seed and tested as equal citizens; a screen that only looks right in one theme is not done. [L1 10.1] No pure black, no pure white outside photos and fixed colour data points. [L1 10.2]
* Default theme follows the system. The app never forces a theme for brand reasons. An in app override setting is allowed. [L1 10.3; resolution M4, section 4]
* Dynamic colour: on the Phone profile it is a user opt in setting, brand seed is default. On widgets it is the default rendering. [Resolution M3, section 4]

### 1.2 Type

* One family portfolio wide: Roboto Flex where available, Roboto or system sans fallback. Weight creates voice, never a family change. Serif is banned from product UI. [L1 6.3] [L3 4.2]
* The Material 3 scale as shipped: 15 baseline plus 15 emphasized styles across Display, Headline, Title, Body, Label. Every text element maps to a role. Hero metrics use Display or Headline emphasized, and the hero number is the same role at the same size in every app. [L1 6.1]
* Hierarchy order is size and weight first, spacing second, colour last. If a screen needs a new colour to explain itself, the type hierarchy has failed and gets fixed first. [L1 6.2]
* Numbers use tabular figures so columns and ticking counters do not jitter. A mono face is reserved for fixed width technical readouts only (timers, code like values). [L1 6.1; L3 4.2; resolution M5, section 4]

### 1.3 Spacing, shape, elevation

* 4dp base grid. Spacing scale: 0, 2, 4, 8, 12, 16, 24, 32, 48. [L3 4.3]
* Shape scale (Material 3): none 0dp, extra small 4dp, small 8dp, medium 12dp, large 16dp, extra large 28dp, full pill. Shared component mapping: buttons full or small, cards medium or large, sheets extra large top corners, chips full. [L3 4.4]
* Density is a token, not a layout rewrite: comfortable for logging and reading, compact for lists and history. [L3 4.3]
* Elevation is tonal surface steps and hairline borders first, shadow second. Shadow tokens exist for floating elements only (sheets, dialogs, TV focus halo). [L3 4.5] [L1 2.4]
* No nested cards, ever. One container level per section; the most important group gets the most space and the brightest surface. [L1 2.4]

### 1.4 Motion

* Mechanism is springs, tokenized, following the Material 3 motion physics system. Expressive springs (overshoot) are reserved for the closed hero list below; standard springs everywhere else. No hand tuned duration and easing curves in native code. Duration tokens survive only as the fallback scale for the web (Capacitor) stack and as ceilings. [L1 8.1; L3 4.5; resolution M1, section 4]
* Duration scale (fallback and ceilings): instant 80ms, fast 150ms (the micro interaction ceiling), normal 200ms, slow 300ms, emphasized 500ms (rare hero moment only). Default curve where a curve is required: cubic-bezier(0.2, 0, 0, 1). [L3 4.5]
* Motion carries state or it is deleted. The remove it test applies: if meaning survives removal, remove it. [L1 8.2]
* Allowed moments, a closed list: item completion check; hero number counting or morphing on change; card expanding to detail (morph, do not swap); selection changing shape as well as colour in segmented controls; primary action button morphing to its confirmation state. Banned: bounce on ordinary buttons, decorative entrance animations, skeleton shimmer as decoration. [L1 8.2]
* Reduced motion: when the system setting is on, springs collapse to fades, the completion check draws without travel, hero numbers change without counting. Meaning never depends on animation. [L1 8.4]

### 1.5 Haptics vocabulary

One shared helper per stack. Token names are the API [L3 6]; the platform bindings and the closed firing list are binding [L1 9.1]. A build with an unbound primary confirm fails acceptance. [L3 6]

| Token | Platform binding | Fires on |
|---|---|---|
| haptic.confirm | CONFIRM | Primary confirms (save, complete, stage advance, mapping assigned, unlock) and item completion |
| haptic.tick | SEGMENT_TICK | Steppers, counters, segmented choices, picker stops |
| haptic.toggle | TOGGLE_ON, TOGGLE_OFF | Switches |
| haptic.warn | REJECT | Failed save, invalid entry, refused action, blocking limit reached |

* Goal reached moments fire haptic.confirm together with the completion check animation and the expressive spring, in the same frame. That synchronized moment, identical across apps, is a deliberate signature. [L1 9.3]
* Long press menus use the platform context click effect only. Nothing else vibrates: no haptic on navigation, tab change, scrolling, screen open, or passive events. [L1 9.1; resolution M2, section 4]
* Haptics always pair with a visual change in the same frame, use performHapticFeedback or Compose haptic types only (never raw vibration calls), and respect the system touch feedback setting. [L1 9.2]
* TV and widgets: the same events bind to visual and motion confirmation instead (focus landing, lit button, pressed state), and the haptic calls that exist for phone class controllers are code verified, since TV hardware has no vibration motor. [L2 X4] [L1 9.2]

### 1.6 Signature habits (the ethos as checkable rules)

1. Calm surface, no decoration competing with content. Surface ladder and hairline borders, not gradients or heavy shadows. [L3 3.1]
2. One accent per app, used sparingly: primary action, focus or selection state, brand mark, almost nowhere else. Semantic colours are status only. [L3 3.2] [L1 7.2]
3. One fact or one decision per surface unit: one fact per widget face, one decision per screen, one primary action per card. [L3 3.3]
4. Ease outranks completeness on first screens: smallest useful version first, sample or ghost state rather than a blank screen or a form. [L3 3.4]
5. Motion is fast, physical, and identical everywhere. Nothing decorative, nothing slow. [L3 3.5]
6. Haptics confirm, they do not decorate, per section 1.5. [L3 3.6]
7. Honest commerce: price up front, free limits stated plainly, no dark patterns, no countdowns, no fake scarcity, on every paywall. [L3 3.7]
8. Adherence neutrality in health and habit surfaces: missing a target is shown in neutral tones with factual copy. No red for a missed day, no shame copy, no broken streak language, anywhere in the portfolio. Streaks celebrate consistency of tracking itself. [L1 3.3]
9. Speed is a feature: each app names its core action and a time budget for it, measured on device. A redesign that makes the core action slower fails regardless of how it looks. [L1 11.3]

## 2. Shared components and patterns: build once, inherit everywhere

### 2.1 Components

Build once per stack (section 5.1), one spec each: anatomy, states, token bindings, minimum target size, focus behaviour, haptic binding, and the golden screenshot that proves it. [L3 5.1] [L1 reuse inventory]

* Theme builder: one seed in, full light and dark role schemes out, three contrast levels, shared type theme with emphasized hero styles. [L1 reuse 1]
* Buttons (primary, secondary, ghost, danger; pressed, disabled, loading states), cards (base, raised, interactive), text fields and steppers, segmented control, switches and sliders, chips, bottom sheets, dialogs (confirm, destructive confirm, single choice), snackbar, top app bar, bottom navigation, tab or segmented page header, progress indicators (linear, circular, momentum strip), search field. [L3 5.1]
* Row component: leading visual in a tonal container, primary text, supporting text, trailing value or status. One anatomy in every app; detail lives on tap, not crammed into the row. The previous value variant is mandatory on repeat entry surfaces: the row shows the last value and delta context inline. [L1 2.1] [L1 2.2]
* Portfolio Action Button: one tap access to the app's core action from every primary screen, same placement, size, haptic, and spring in every app. [L1 1.4]
* Animated completion check: the check animates in place, row state changes in the same frame, haptic.confirm fires with it. No modal, no focus stealing toast, no navigation away. [L1 2.3]
* Chart kit, one implementation: trend line chart (smoothed trend first, raw points de emphasized, interval averages above the chart, interval chips, tap and hold tooltip), bar versus target chart, reference range bar, single goal arc, and the shared full screen chart view every chart opens into. [L1 3.1] [L1 3.4] Chart form follows the data: arc only for a single daily goal and visually distinct from Apple's reserved Activity rings, bars for part to whole on one target scale, lines only for change over time. [L1 3.2]
* Empty state component and insufficient data chart state: one composition (icon from the shared set, one calm sentence that teaches what belongs here, the single primary action). A chart with insufficient data states what it will show and the threshold, with the entry action attached. A blank chart area is a defect. [L1 5.1] [L1 5.2]
* Icon set: one library, one stroke weight, one size scale. [L3 5.1]
* Widget scaffold (Glance profile): hard codes frame fill, system corner radius, and 16dp padding so no individual widget can drift. [L2 W3]
* TV scaffold and focus treatment (TV profile): bakes in the overscan safe area and the one shared focus treatment. [L2 T6] [L2 T1]

### 2.2 Patterns (recurring flows)

Patterns are where per app re-derivation dropped things, so patterns are shared before more components are. [L3 5.2]

* Dashboard scaffold (Phone): hero metric, today list, insight card, habit or history card, in fixed order. Users may reorder cards below the hero; the choice is remembered; the hero itself may never be removed. [L1 1.1] [L1 1.3]
* Speed pattern: optimistic UI everywhere (the logged item appears in the same frame as the tap, sync happens in the background) and loading states are skeletons shaped like the incoming rows and cards. A centred spinner on a primary screen is a defect. [L1 8.3]
* Onboarding: value first, account later, tutorial never. First launch lands inside the real product; no carousel, no coachmarks, no account wall. Default cap is three beats: the promise with the hero surface visible, the first useful action completed inside onboarding, then permissions or account only if truly needed, in context. Exception: where a computed result genuinely needs inputs (Daily Lift targets, Second Draw panels), a longer one question per screen checklist is allowed, and it must include a mid flow reveal moment and a plain language "how" link on every computed figure. [L3 5.2] [L1 4.1] [L1 4.2; resolution M6, section 4]
* Paywall: one shared layout and one screen. Benefit list with icons (never a carousel), tier table, lifetime option where the app offers one, FAQ below the fold of the same screen, price and billing shape in the first viewport, free tier stated honestly, restore purchase visible. Shown after the first value moment, never on first open. [L1 4.3] [L3 5.2]
* Settings: grouped sections in one fixed portfolio order (Appearance, Notifications, Data and backup, Subscription or Unlock, About and support), so settings learned in one app are findable in every other. [L3 5.2]
* Error and offline states: one composition each. Error copy states what happened and what the user can do, never a raw exception. [L3 5.2]
* History or log list: day grouped entries with a summary header. One pattern for Daily Lift history, Today Counts history, Second Draw marker history, JobLedger activity. [L3 5.2]
* Detail sheet: tap a list item into a bottom sheet with the value large, the context small, edit actions at the bottom. [L3 5.2]
* Data reading pattern (Second Draw class): big current value, unit, reference range position bar, trend sparkline. Shared as a spec so any future health or finance app inherits it. [L3 5.2]

### 2.3 Divergence budget

Each app keeps at most three named signature surfaces of its own (section 7 names them). Everything else must be inherited. A surface that cannot be assembled from shared components is a candidate system addition, proposed in the app brief with its traced reference, never a private invention. [L3 5.3] [L3 9.2]

