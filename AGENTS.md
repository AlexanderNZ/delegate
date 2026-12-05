# Agent instructions

This repository holds the `delegate` kit: two skills in `skills/`, and the `delegate` Python package in `src/delegate/`, with its tests in `tests/`.

- The agent rules for this repository are in `docs/agents/delegation.md`. Read that document before you change a file. Its gates and hotspots bind every agent.
- The spec and the tickets are GitHub issues on this repository. The spec is issue #1.

## Design

- Tokens: the terminal roles and glyphs are in `src/delegate/run/output.py` (`PAINT_ROLES`, `Glyphs`); the docs site tokens are in `docs/stylesheets/delegate.css`. `design/docs/tokens.md` is their spec.
- Components: the terminal views are in `src/delegate/run/` and `src/delegate/cli/`; the docs theme is `overrides/`, `docs/stylesheets/` and `docs/javascripts/`.
- Copy: the strings are in the code. `design/docs/copy-deck.md` gives each a permanent key, `<area>.<name>` with the name in camelCase, for example `common.lastActivity`.
- Frame IDs: W<n> a terminal surface, E<n> a terminal state or edge case, D<n> a docs site page. IDs are permanent. `design/docs/screen-map.md` lists each frame.
- Design system: Delegate Design System (https://claude.ai/artifact/TUTaLuduY6JHbPichrrmzj)
- Handoff: an imported Claude Design handoff goes to `design/`, outside `docs/` so that the docs site does not publish it, and Git keeps the earlier ones.
