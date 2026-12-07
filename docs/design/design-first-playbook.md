# Design-First Playbook — portfolio-wide

**Settled by Jason, 2026-11-08**, out of the Hero Widgets design saga (vc119–vc131, issues #113/#117–#120/#125–#128).
Jason's rule: *"Future projects should be nailed with clean functional design up front. I'd much rather test widget placement than keep stumbling over clumsy design."*

The cost this playbook exists to never pay again: Hero Widgets shipped its functionality early, then spent a full redesign (four slices), a completion-defect rewrite, a second spec pass, and a long on-device acceptance pass re-finding design problems that a complete up-front design would have prevented. Jason's acceptance time went to design clumsiness instead of product behavior.

## The gate

**No app build starts until its design spec exists and is complete.** The spec is a kickoff artifact, written before implementation, covering:

1. **Reference study** — how category leaders + platform guidelines do each surface (existing doctrine; the study feeds the spec, it is not a substitute for it).
2. **Surface map** — EVERY user-reachable screen listed: primary screens, purchase/unlock, error and fallback states, share-sheet and other side-door entry points. The set is closed: if a user can reach it, it is designed. A design covering most surfaces is an unfinished design.
3. **Navigation model** — one home, how every screen is reached, depth ≤ index → category → item. Side doors that bypass a settled model are designed out or routed through it.
4. **Design system substrate** — built FIRST, before screens: card geometry + one padding recipe per card kind, row anatomy, button styles (primary/tonal/text), tab/segmented control, switch, type scale, background treatment. One implementation of each, shared. Screens consume the system; no screen hand-rolls a value the system owns, and no post-hoc restyle passes.
5. **Pattern-per-job table** — every recurring job (grant a permission, pick a value, confirm, stage-and-apply) gets ONE interaction pattern used everywhere it appears.
6. **Content rules** — no internal artifacts on user surfaces, ever: no instance IDs, no raw hex/format strings in main flows, no diagnostics, no developer toggles. Power inputs (e.g. custom hex) sit behind a plain-language disclosure. Information lives where it belongs: version/About on the identity surface, maintenance actions with the thing they maintain.
7. **Preview & data rules** — every preview renders real user data or a deliberately staged sample; a placeholder ("Loading…", empty state) is never an acceptable preview. Appearance-changing screens pin their preview.
8. **Layout law** — no long-scroll layouts: categorized short screens, grouped cards, tabs/segmented panels, collapsed groups, each panel fitting without internal scroll on the folded cover screen; two-pane only as an unfolded enhancement (≥840dp), never degrading the folded flow.
9. **Catalog/commerce organization** (when the app has a catalog) — organize by the dimension users shop (for widgets: size, then function); tiers mix in one catalog with badges and paywall-on-tap — never a segregated Pro tab; a filter (All/Free/Pro) is allowed, segregation is not. Free items are never re-gated after shipping.
10. **Interaction finish** — controls update in place: toggling, sliding, or selecting never rebuilds or repaints its section or screen (the value, the control state, and the preview change — nothing else redraws), and flow transitions (confirm, place, apply) complete with no full-screen flash or blank frame. A repaint or a flash is a finish defect wherever it occurs (Hero lesson, 2026-11-08: 12h→24h toggle redrawing its section; placement confirm flashing the screen).
11. **Acceptance checklist** — written in the spec, rule by rule, as behavior proofs on a real device (folded + unfolded, upgraded install with real user data), not state checks.

## Standing consequences

- **Design debt is paid during the build, not discovered at acceptance.** Jason's acceptance pass is for product behavior (placement, live data, feel) — if it surfaces design clumsiness, the process failed, not the pass.
- **Pre-handover audit (Jason, 2026-11-08: "Things like this can't keep getting missed")**: no build reaches Jason on tests + code inspection alone. The builder first walks EVERY surface on a real install (screenshots folded + unfolded, every control exercised once, every flow walked end to end) and checks each against the spec — repaints, flashes, dead or duplicate controls, clipped titles, placeholder previews are found and fixed BEFORE delivery. Tonight's count is the reason: Jason found seven finish defects in under an hour (#125–#131 + the Unlock title) that successive "complete" passes had all missed, because they verified state instead of looking at the product.
- **Multi-slice design work delivers whole**: one build, one verdict. No piecemeal review.
- **Completion is the user's whole-product verdict** ("reads as one finished product"), not a rule checklist passing silently — the checklist serves the verdict, never replaces it.
- **Inheritance**: every portfolio app starts from this playbook + the Nov 7 reference-study doctrine. A deviation needs an app-specific reason recorded in that app's spec.

## The Hero lessons, compressed

- A redesign layered over legacy construction (post-hoc regroup/restyle) reads as disjointed no matter how good the layer is — build screens on the system directly.
- The screen nobody redesigned (Unlock) is the one that asks for money. Surface inventories must be exhaustive, including the boring ones.
- Settled models leak through side doors (share-sheet theme change) unless every entry point is in the map.
- Hand-maintained duplicate enumerations (rosters, provider lists) drift; one authoritative source, consumed everywhere.
- "Closer but disjointed" is a system problem, not a screen problem: five padding recipes and two tab controls will read as thrown-together even when every individual screen is decent.
