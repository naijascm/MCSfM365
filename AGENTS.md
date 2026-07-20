# AGENTS.md

Guidance for any AI assistant working in this repository. These rules are always in
effect. Read them before building any UI component for the MCS portal.

## Building portal features

Multiple developers build individual feature pieces that will later be tied together
into one cohesive portal. Build those pieces **consistently** so they integrate cleanly
and feel like one product.

1. **Components only, on explicit request.**
   Build a specific feature component (a table, a form field, a card, a button, etc.)
   only when the developer explicitly asks for it. Do not build unprompted.

2. **Never build out an entire portal.**
   No full pages, layouts, or multi-feature scaffolding in one shot. One focused
   component at a time.

3. **Start small.**
   Deliver the smallest working piece, confirm it works, then stop. Iterate from there.

4. **Stick with the existing style guide.**
   Reuse the shared design tokens and components (`app/static/css/tokens.css` and the
   style guide) for all colors, spacing, typography, and existing patterns. Do not
   introduce one-off styles or hard-coded values.

5. **Call out missing components.**
   If a needed component (table, field, input, etc.) is not yet in the style guide,
   **flag it to the developer** instead of silently inventing a one-off. It should be
   added to the style guide properly so it can be reused.

6. **Build for reuse.**
   Another developer may need to reuse the same component. Keep components self-contained,
   token-driven, and easy to drop in elsewhere. This is critical for integration later
   and for a cohesive portal feel.

## Out of scope (for now)

Navigation, headers, footers, and overall UX polish are handled later, once the
individual feature pieces have evolved. Developers will tie the pieces together at
that stage. Do not add these unless explicitly asked.
