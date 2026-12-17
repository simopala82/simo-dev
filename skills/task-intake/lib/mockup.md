# Mockup for a UI change

Read at phase 3, before presenting, when the task changes what a person sees or does in a UI: a screen, page, form, component, layout, chart or dashboard, or an interaction. Not for CLI text, logs, APIs, refactors with no visible change, or a change the direction message already shows exactly (a label, a color). The user asking for a mockup, or to skip it, overrides this.

## Build

- One mockup, of the recommended approach only, from the skeleton in `$R/lib/mockup-template.md`: resolve `R` with phase 1's `R=` line plus `echo "$R"`, then Read that literal path first; never the visualize `read_me` tool. A variant grid only for visual variants of the recommended approach, never one card per candidate approach.
- Start from the current UI when there is one (the code the change touches), so the mockup shows the change in place.
- Write it to `$HOME/.claude/simo-dev/mockups/<TASK>-mockup.html` (`mkdir -p` the dir), the plugin's state dir: never inside the repo or a worktree. The flow deletes it only when grill-me design mode replaces it (below).

## Show

- `mcp__visualize__show_widget` not yet callable → `ToolSearch` `select:mcp__visualize__show_widget` once. Available → show the mockup inline, `title` a short snake_case name of the change plus `_mockup`, `widget_code` the skeleton's `<style>` block plus the body markup (no `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`). Unavailable, or it errors → skip the preview, no retry: the file stands.
- In the direction message: the file's absolute path, and what the mockup leaves out (real data, states not drawn).

## Gate and after

- Phase 3's go approves the mockup too. Changes to it → revise the file, show it again, ask again.
- The user picks `simo-dev:grill-me` design mode instead → delete this file: grill-me's mockup is the one. Decisions mode changed what the mockup shows → revise it and show it again before the go.
- The approved mockup: the `<TASK>-mockup.html` above; after grill-me design mode, the `docs/specs/…-mockup.html`, under `<WT>`, cited by the `docs/specs/…-design.md` that the task's diff from `origin/<base>` adds (committed, staged or untracked). Two such specs citing a mockup → ask which one; cited but missing → ask. Under autorun: park on either.
- Phase 6, also after a resume or a compaction: the approved mockup exists → build what it shows. A part that has to differ → ask first, like any change outside the direction. A resume that started a new task has a new `<TASK>`, so the old file is not found under it: with no spec in the diff either, when the task changes a UI, ask whether a mockup was approved.
