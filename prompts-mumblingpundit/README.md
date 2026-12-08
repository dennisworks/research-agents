# mumblingpundit run prompts

Fallback prompt tree for the **mumblingpundit** backend. The image ships it at
`/app/prompts-mumblingpundit`, and a run selects it with `--prompts-dir
prompts-mumblingpundit` (the author's agent-control passes this for the
mumblingpundit agent). Self-hosted, you can instead bind-mount it over
`/app/prompts` or pass it as `scripts/manual-poll.sh`'s second argument.
`--env-file` alone only loads env vars: without one of these, a run uses the
baked-in dennisworks `prompts/`. Resolution order and file format are identical
to `../prompts/README.md`.

mumblingpundit's real briefs come from its **own backend queue**
(`/api/research/prompt`, fed from the admin UI), which is resolved *before* any
local file. This directory exists only so an empty-queue run still has a
mumblingpundit-specific fallback (`default.md`), never the dennisworks default.

`default.md` is a copy of mumblingpundit's own editorial brief
(`docs/research-prompts/default.md` in that repo, the source of truth) with
`category: Commentary` frontmatter added. Edit it there first, then copy it
here.
