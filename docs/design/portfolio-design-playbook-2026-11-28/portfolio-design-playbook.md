# Portfolio Design Playbook
## Wak Design System (WDS), version 1, 2026-11-28

Synthesized from the three design dive lanes of 2026-11-28. Rule tags trace every rule to its lane: [L1] phone patterns, [L2] widgets, ambient, and TV, [L3] system and signature. Conflicts inside a single lane were resolved inside that lane and are not reopened here. Conflicts between lanes are resolved in section 4, and the merged rules below already follow those resolutions.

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

## 3. Context profiles

What travels across all profiles: colour roles, type family, shape language, copy voice, token structure. What never travels: density, navigation model, and input assumptions. A feature moving to a new surface starts from its user job and is recomposed; a phone layout screenshot is not a design input. [L2 X1] [L2 X2]

### 3.1 Phone profile (the default)

All foundation rules as written, plus:

* Today first: the first screen is the dashboard scaffold answering today at a glance. No app opens on a feed, a settings shaped list, or a marketing screen. [L1 1.1]
* At most three primary signals above the fold, named in the app's design brief; a fourth may not be added. The top of the screen is understandable in one to two seconds. [L1 1.2]
* Touch target floor 48dp. In active session modes (workout in progress, counting), targets and type grow and non essential rows collapse. These are context modes, not separate themes. [L2 W6, applied] [L1 2.5] [L3 4.2]
* Density is high but quiet inside working lists: compact rows, muted secondary text, hairline or tonal separation. [L1 2.4]
* Core action time budgets, measured on device: Daily Lift logs a set in under 5 seconds of interaction; Today Counts counts in one tap; JobLedger logs an activity in under 10 seconds; Second Draw reads a result in one glance at the range bar. [L1 11.3]

### 3.2 Glance profile (Hero Widgets, Dockside ambient)

Only the rules that differ from the foundation and Phone profile:

Widgets [L2 section 1 and 2]:

* W1. One job per widget, one hero datum, at most two or three supporting details. Crowding is fixed by removing information, never by shrinking type. Every catalog widget declares its one question in its spec; four or more competing elements at small size fails design review.
* W2. Reflow across discrete size buckets, never scale. At least two buckets designed independently (compact and expanded); the expanded bucket earns space with added content, not bigger type. Layouts are specified in dp breakpoints, never launcher cell counts.
* W3. Fill the frame: touch at least two opposing edges, system widget corner radius (capped at 28dp, set by the host, an exception to the app shape scale), 16dp internal padding, inner radius equals outer radius minus padding.
* W4. Dynamic colour is the default background and surface source, so the widget sits naturally on any wallpaper in light and dark. Identity is carried by layout, typography, and the hero treatment. A fixed brand background is only an explicit user chosen theme option. [Resolution M3]
* W5. Honest previews and real zero states: the picker preview is generated from the widget's actual render with representative data. Every widget spec includes empty state and signed out state designs that scale without dead areas and carry a use case or a call to action.
* W6. Every meaningful element is its own tap target (48dp minimum) deep linking to the exact place that element represents. One fallback target on the widget body is allowed; distinct elements carry distinct targets wherever the data supports it.
* W7. Freshness is a design feature: where data can age, the widget shows when it was updated. A clock or event widget never shows a time that can be silently wrong.
* W8. Works instantly on placement with a sensible default; configuration is optional and never opens on first placement unless the widget is meaningless without one choice. Reconfiguration is available later through long press.
* W9. Templates first, editor second: the shipped product is a gallery of finished, named styles per widget, switchable in two taps. Deep per element editing is not a v1 feature; if an advanced editor ever ships, it is a separate pro surface over the templates.
* W10. Configuration previews render live at the widget's actual placed size on a sample home screen backdrop. Switching styles is reversible in one tap and never destroys data choices.
* W11. Per instance settings, stored per widget id, persisted across updates and reboots. Two copies of one widget with different data or styles is a supported, tested case.

Ambient and standby (Dockside) [L2 section 3]:

* A1. The clock is the interface. Default face: time first, date second, at most one further element. Any face that needs a second glance to find the time fails review. Faces are judged at the real viewing distance and angle; in app previews render on a nightstand style backdrop at reduced scale.
* A2. Night mode is a separate design, not a dimmer: below an ambient light threshold, a dedicated night rendering, monochrome in a single warm or red hue on true black, filled blocks removed. Automatic on ambient light where exposed, with manual override and scheduled fallback.
* A3. Burn in and power by design: true black backgrounds, lit pixels sparse and thin (under 10 percent lit in night mode), time updates at most once per minute in the ambient state, seconds and smooth animation disabled, content inset so a small periodic layout shift never clips the time.
* A4. Calm means no demands: no notifications, no unread counts, no pulsing elements, no attention animation. Motion is limited to the minute change and slow subtle transitions. Secondary pages (weather, calendar, photos) are full screen, one idea per page, reached by intentional swipe only, never automatic rotation.
* A5. Type for the pillow test: primary time digits occupy at least half the screen height in landscape, in a face with even stroke width and open apertures. Decorative faces are allowed in the gallery only if they pass the same size floor. Every face must also read perfectly on pure black with its background removed (the StandBy survival constraint). [L2 C6]

### 3.3 TV profile (TV Remapper and queued TV utilities)

Built on androidx.tv.material3, sharing colour roles, shape names, motion tokens, and voice with the phone system. [L3 7] Only the rules that differ:

* T1. Focus is the cursor and must be unmissable: scale increase of about 1.1 times or larger, combined with a high contrast outline, elevation shift, or luminous halo. Focus is never carried by colour alone. One shared focus treatment across all portfolio TV apps; it is the single highest value shared component in the TV portfolio. [L2 T1] [L3 7]
* T2. Every interactive element is a focus stop, and movement follows the picture, not the view order. Primary actions sit within one or two D Pad presses of the focused content. Focus order is an acceptance test run with the remote on the real device: full traversal in visual order, no unreachable element, no focus trap, no unexpected jump.
* T3. No pointer assumptions: everything is reachable and reversible with four directional keys plus Select, Back, and Home. Sliders become stepped rows; drag to reorder becomes move up and move down actions.
* T4. Focus restores like state: returning to a screen restores focus to the element the user left; a screen that first appears places initial focus on the obvious primary element, never nowhere and never on a destructive action. A screen that opens with no visible focus is a release blocking defect.
* T5. Type floor: body and labels at 18sp minimum, primary values and headings at 24sp and up, the single most important readout on a screen at display size. Light text on dark, sans serif with even strokes, no lightweight fonts, text in small scannable chunks. A screen that needs smaller text to fit is redesigned, not shrunk. Data density is carried by the fixed detail zone and paging, never by smaller type. [L2 C4]
* T6. Overscan safe area and the 960 by 540dp canvas: all critical content inside 48dp left and right and 27dp top and bottom margins, text inside a 10 percent margin where panels crop aggressively. Navigation sits on the left or right edge. Focus scale effects are accounted for inside the safe area so a scaled edge card never clips.
* T7. Design around the keyboard: input paths in order are voice, phone handoff, activation code or QR. Anything longer than a few characters goes to the phone by QR. TV Remapper's QR profile sharing is the portfolio reference implementation.
* T8. Motion is fast and quiet: focus movement tracks D Pad repeats with no animation backlog. Decorative entrance animations are banned on browse screens.
* T9. The banner is the storefront and shows the product working: TV banner 320 by 180 with the product's promise in one image (for Remapper, a remote with visibly relabeled buttons). Inside the app, the first screen is a hero state, not a settings list: the hero visual large, the focused item's detail in a fixed detail zone, rows of actions or content below, settings last.
* T10. Shelves and rows where content is list shaped: horizontally scrolling rows stacked vertically, long rows peek the next card, focused item details in the fixed detail zone. A utility with only a handful of actions collapses to a single focused action list; the signature on TV is the focus treatment and hero state, not the shelf. [L2 C5]
* T11. Screens are states, not pages of text: large visuals and state changes, at most one short line of text per state. Instructions are shown as a picture of the action. Remapper's press the button setup (press a physical button, it lights up on screen, pick the action) is the exemplar for every TV first run experience.

## 4. Cross lane conflicts, resolved

* **M1. Motion mechanism.** L1 specifies springs and bans hand tuned duration and easing curves; L3 ships a duration and curve token table. Winner: L1 on mechanism (springs are the native implementation, per the Material 3 motion system both lanes cite). Loser: durations as the native spec. Kept from L3: the duration values as the web stack fallback and as ceilings, including the 150ms micro interaction ceiling. Recorded in section 1.4.
* **M2. Haptic vocabulary scope.** L3 names five tokens including select (bound to tab change) and success (a separate pattern); L1 specifies a closed firing list mapped to platform constants and bans haptics on navigation. Winner: L1 on what fires. Loser: select on tab change, and success as a separate feel. Kept from L3: the token names as the shared API, which is what makes the vocabulary inheritable and auditable. Goal moments use haptic.confirm plus the expressive spring per section 1.5.
* **M3. Dynamic colour default.** L1 makes brand seed the default and dynamic colour an opt in; L2 makes dynamic colour the widget default. Winner: split by profile. Phone: L1 (seed default, dynamic opt in), because sibling recognition in the store depends on stable per app colour [L1 conflict 4]. Widgets: L2 (dynamic default), because a widget lives on someone else's home screen and fitting in is the feature [L2 C1]. L3 agrees with the split: its Hero Widgets theme is dynamic first with a fallback seed. [L3 4.1]
* **M4. Dark theme default.** L3 habit 1 describes dark first surfaces, traced to Linear; L1 rules system default and bans forcing a theme for brand reasons. Winner: L1. Loser: dark as a forced runtime default. Why: these are daily use health and utility apps opened in gyms, kitchens, and daylight, where legibility in variable light governs [L1 conflict 3], and widgets must follow the device day and night theme in any case [L2 W4]. Dark remains a generated, equal citizen theme and a required store screenshot frame.
* **M5. Number typography.** L1 specifies tabular figures in the family font; L3 reserves a mono face for counts, lab values, and timers. Winner: L1 as the default for all data numbers. Loser: mono as the general data face. Kept from L3: mono for fixed width technical readouts only, where column alignment is structural rather than presentational.
* **M6. Onboarding length.** L3 caps onboarding at three beats; L1 allows a long checklist where computation genuinely needs inputs. Winner: L1's exception, narrowly: only Daily Lift and Second Draw class setup may exceed three beats, and only with the reveal moment and how link requirements. L3's three beat structure still governs the opening of every flow and the cap for all other apps. Why: copying MacroFactor's length without its clinical necessity delays first value, but banning the exception would make honest computed targets impossible. [L1 conflict 2]
* **M7. Widget corner radius.** L2 takes the widget radius from the host system (capped at 28dp); L3 defines an app shape scale. Not a true conflict: the host owns the widget's outer shape, so W3 is a Glance profile exception to the shape scale, recorded once here. App controlled surfaces use the section 1.3 scale everywhere, including inside widgets below the outer frame.

Agreements stated once, so no builder has to reconcile them: 48dp minimum target on Android surfaces [L1 2.5, L2 W6, L3 4.2]; tonal surfaces and hairline borders over shadows [L1 2.4, L3 4.5]; one accent discipline [L1 7.2, L3 3.2]; TV focus scale of 1.1 or larger, never colour alone [L2 T1, L3 7]; templates over a free editor for widget configuration [L2 C2, unopposed]; adherence neutrality [L1 3.3, unopposed].

## 5. Reuse mechanics

### 5.1 Artefacts (the minimum set, nothing more) [L3 9.1]

1. **tokens.json**: one W3C format token file (stable October 2025), three tiers (primitive, semantic, component), with per app theme blocks and per profile overrides in the same file. One file, one home, versioned. Each app generates its platform theme from it: Compose MaterialTheme for native apps, CSS variables or theme objects for Capacitor apps.
2. **DESIGN.md** at the system root: the ethos (section 0 and 1.6), the token rules, the component and pattern specs with their traced references, the haptic and motion bindings, the store kit rules, and the divergence budget rule. This playbook is its seed; DESIGN.md is the living document every lane brief cites.
3. **Component packages, two stacks only**: one shared Compose module for native Android and TV (TV profile on androidx.tv.material3), and one shared web component set for Capacitor apps. Versioned like a product; apps pin a version and upgrade on their own cadence. The coordinator owns the system.
4. **Golden screenshots**: one reference capture per shared component and pattern, per profile, stored with the system. Acceptance compares a build's captures against the golden set for inherited surfaces and against its own brief for signature surfaces.

Plus the store kit, built once [L3 8]: icon family on one construction grid (full bleed tonal surface from the app seed, same glyph weight and corner geometry, one recognisable object per icon, readable at thumbnail size); screenshot template in three profile variants (headline band in the shared type style, sentence case, benefit led, five to eight words; device frame treatment; background tonal surface from the app theme); feature graphic template (one focal visual, headline in shared type, small brand chip, centre kept clear of the overlay zone; 1024 by 500, icon 512 by 512 per Play requirements); copy kit (short description formula and full description structure with a pricing honesty line); developer page coherence (same lockup, ordering, and support pattern, so the portfolio reads as one studio's shelf).

### 5.2 New app inheritance checklist [L3 9.2]

A new app starts from the system, in this order, each step a checklist item in its first board item or brief:

1. Copy the theme block: pick a seed accent, name the app's three or fewer signature surfaces, pick the context profile.
2. Generate the platform theme from tokens.json. No hand written colour, spacing, radius, or duration values anywhere in app code; the grep check for raw hex and raw dp values outside the generated theme enforces this mechanically.
3. Assemble screens from shared components and patterns first. Anything that cannot be assembled is proposed as a system addition in the brief, with its traced reference.
4. Write the app brief as a delta on DESIGN.md: only what differs (signature surfaces, copy, data patterns), with the standing sections inherited by reference (haptics, motion, paywall, onboarding, store kit). Briefs fail when they restate standards unevenly; inheritance by reference fixes that structurally.
5. Produce the store kit from the templates with real captures, including the first screen check, before the first listing submission.
6. Run the acceptance checklist (section 6) against the golden set and the brief delta, with screenshots as evidence, before delivery.

### 5.3 Minimum viable first build (if only five things get built) [L3 9.4]

1. tokens.json with colour roles, type scale, spacing, radius, and motion, plus the three context profiles.
2. The haptic and motion vocabulary as one shared helper per stack.
3. Six shared components done properly: button, card, list row, bottom sheet, dialog, segmented control. These six cover the majority of every app's surface area.
4. Three shared patterns: onboarding, paywall, settings, plus the empty state composition.
5. The store kit: icon grid, screenshot template, feature graphic template.

Everything else is phase two, added when a second app needs it: share on second use, not on speculation. First artefacts on approval: tokens.json and DESIGN.md, seeded from Daily Lift's existing Regimen system and the TV Remapper brief's focus treatment, with JobLedger as the first inheritance proof because its surfaces already pass the ethos audit. [L3 12]

### 5.4 Governance, deliberately light [L3 9.3]

One owner (the coordinator), one token file, one system document. No committee, no design ops job, no Figma first workflow: code and golden screenshots are the source of truth for lane built apps. The system is versioned semantically; a token change never silently rewrites a shipped app. Changes enter through one route: a proven need in a real app, added to the system with its traced reference, then available to all (the Remapper focus treatment promotion into the TV profile is the worked example). Quarterly pruning: any shared component unused by two or more apps, and any token nobody consumes, is a deletion candidate.

## 6. Acceptance checklist: what any build in any app is judged against

Merged and deduplicated from the lanes' checklists [L1 acceptance checks] [L2 sections 1 to 6] [L3 8, 9.2]. A build that fails any item does not ship; the failing item is named, never padded into a pass.

Buyable bar and store:

1. Store screenshot test: a stranger seeing two portfolio apps side by side identifies them as siblings within seconds (same dashboard order, row anatomy, chart style, screenshot template; different seed and hero metric). [L1 11.4]
2. Screenshot set follows the shared template: frame 1 the signature surface in its best state with the app's one line promise, frame 2 the fastest core action, frame 3 the progress or trend view, frame 4 the insight competitors do not have, frame 5 dark mode, frame 6 the home screen widget where one exists. Headlines are benefit statements, never feature lists. Every frame is a capture of the shipped UI, not a mockup. [L1 11.1] [L3 8]
3. First screen check: the literal first store screenshot and the literal first in app screen are reviewed side by side before any listing ships, and they tell the same story. [L3 8]
4. Icon reads at thumbnail size and sits visibly in the icon family. [L3 8]

First screen and every screen:

5. The hero metric is readable in two seconds and uses an emphasized type role; at most three primary signals above the fold. [L1 1.2, acceptance 1]
6. Every colour resolves to a theme role; saturated colour appears only in data, category markers, and the primary action. No raw hex or raw dp values outside the generated theme. [L1 acceptance 2] [L3 9.2]
7. Lists use the shared row; repeat entry rows show the previous value inline. [L1 acceptance 3]
8. Charts show trend before raw data and carry interval chips and a hold tooltip. [L1 acceptance 4]
9. No red, no shame copy, no broken streak language anywhere on the screen. [L1 acceptance 5]
10. Logging actions update optimistically; loading is a shaped skeleton, never a centred spinner. [L1 acceptance 6]
11. Motion, if any, names the state it carries and uses a spring or duration token; haptics, if any, are on the section 1.5 map, and every primary confirm carries its bound haptic. [L1 acceptance 7] [L3 6]
12. The screen works in light and dark, at large font scale, and with reduced motion on. [L1 acceptance 8]
13. The empty state of the screen exists and uses the shared component; chart empty states name what will appear and after how much data. [L1 acceptance 9] [L1 5.2]
14. A reviewer can name the portfolio signature moment the screen supports, or the screen does not ship. The app's core action meets its section 3.1 time budget on device. [L1 acceptance 10] [L1 11.3]

Glance surfaces, additional:

15. Each widget declares its one question; smallest bucket shows the hero datum plus at most two supporting elements; at least two independently designed size buckets; honest generated preview; designed empty and signed out states. [L2 W1, W2, W5]
16. Widget data currency is visible where data can age; per instance settings survive update and reboot. [L2 W7, W11]
17. Each Dockside face passes the pillow test (time digits at least half the landscape screen height), ships a dedicated night rendering, and passes the night lit pixel audit. No badges, counts, or attention animation on any face. [L2 A5, A2, A3, A4]

TV surfaces, additional:

18. Scripted remote traversal of every screen passes: every interactive element reachable, focus movement follows the picture, focus restores on return, no screen opens without visible focus. [L2 T2, T4]
19. Type floors hold (18sp body, 24sp primary) and all critical content sits inside the overscan safe area with focus scale accounted for. [L2 T5, T6]
20. No flow requires typing more than a few characters on the TV; longer input goes by voice or QR handoff. The banner shows the product working. [L2 T7, T9]

## 7. Per app application table

Seed status key: every seed below is proposed by L3 4.1 and awaits Jason's approval unless marked settled. Signature moments are chosen, one per app [L1 11.2] [L2 X3]. First design debt fix is the first playbook application for that app; items traced to the 2026-11-27 design audit are marked (audit).

| App | Seed colour (status) | Signature moment | Profile | First design debt fix |
|---|---|---|---|---|
| Daily Lift | Energetic green (proposed) | The previous performance set row that completes with the synchronized check [L1 11.2] | Phone | Rebuild the first screen on the shared dashboard scaffold and pass the first screen check; the shipped first screen had visibly broken copy layout because no shared check existed (audit) [L3 2.2] |
| Hero Widgets | Dynamic colour default (settled, [L2 W4]); violet fallback seed (proposed) [L3 4.1] | The hero datum treatment on the widget face [L2 X3]; press and preview at real size is its configuration moment [L1 11.2] | Glance | Freshness and zero states: every widget shows data currency and ships a designed empty state with an honest generated preview [L2 W7, W5] |
| Today Counts | Clear blue (proposed) | The big counter tap: tick haptic and morphing total [L1 11.2] | Phone | Shared row gains yesterday and the 7 day average inline; counting becomes the reference implementation of haptic.tick [L1 2.2, 9.1] |
| Dockside | Warm amber at low luminance (proposed); night rendering monochrome in one warm or red hue [L2 A2] | The default face's numerals [L2 X3, A5] | Glance (ambient) | Ship the dedicated night rendering for every face and run the lit pixel audit; night is a separate design, not a dimmer [L2 A2, A3] |
| Second Draw | Clinical teal (proposed) | The range bar with the result marker and a plain language flag [L1 11.2] | Phone | Adopt the haptic vocabulary: it was absent from the spec and the build entirely (audit) [L3 2.2]. Its range bar is already the portfolio reference chart and is built first for reuse [L1 3.2] |
| JobLedger | Professional indigo, Linear #5E6AD2 as the reference point (proposed) | The pipeline board moving a card with optimistic speed [L1 11.2] | Phone | Bind the haptic vocabulary in the brief and spec: the taps exist in code but were never written into the brief (audit) [L3 2.2]. JobLedger is also the first inheritance proof for WDS [L3 12] |
| TV Remapper | High contrast cyan, TV profile only (proposed) | The focus treatment plus the lit button remote diagram [L2 X3, T9] | TV | Promote the Remapper focus treatment into the shared TV profile so the next TV app inherits it, and evidence the haptic binding in shipped surfaces (in the brief but never evidenced, audit) [L3 7, 2.2] |

Signature surfaces beyond the one moment (the divergence budget, at most three per app) [L3 5.3]: Daily Lift, the set grid and workout player. Hero Widgets, the widget faces themselves. Dockside, the clock faces. JobLedger, the pipeline board and stage advance moment. Second Draw, the range position bar as hero. TV Remapper, the press the button mapping screen. Today Counts, the counter face itself.
