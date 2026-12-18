---
type: reference
parent: AGENTS.md
description:
  Read before writing, extending, moving, or deleting +dev research that explains a
  public repository's design (Roost, nut, dotfiles/chezmoi, sase-bob, and others), and
  before editing such a repository's docs from +dev. Keeps the research index, the
  repository's docs, and each report linked both ways.
---

# Public Repository Research Links

Every `+dev` research report is published in the public `bbugyi200/dev--research`
repository. When a report explains why a public repository works the way it does,
readers of that repository should reach it from the page where they learn the feature,
and the report should point back to the code. Work that adds, moves, or removes such a
report, or rewrites docs that cite one, is not finished until the index, the
repository's docs, and the report agree.

## What qualifies

Link a report when it explains a public repository's current design: a decision, a
rejected alternative, a failure the code now handles, or a test or acceptance method.
Point-in-time status answers, reading guides, and questions about Bryan's own setup stay
unlinked. Plans, beads, and agent records are process history, not documentation; commit
trailers already link the agent record.

Link public editions only. Reports about public code use synthetic examples and omit
hostnames, machine inventory, logs, personal accounts, and private screenshots. Private
originals stay in `+tailnet`. Public research reports and covered repository docs never link `bbugyi200/tailnet`, private runbooks, local paths, or `research:` references (`dev`'s own `README.md` is the sole exception, linking `bbugyi200/tailnet` as its private companion project with an explicit access note).

## Where links go

1. **Index**: `202612/public_repositories.md` in the research sidecar lists every
   covered repository under a `## [owner/repo](url)` heading with a
   `Research | What it covers` table. Add the row with the report, and add a heading for
   a newly covered repository. Never move the index; public READMEs link its headings.
2. **Repository docs**: the README links the repository's index heading (GitHub
   renders `## [bbugyi200/roost](…)` as `#bbugyi200roost`). Roost and nut use a
   `Public background:` bullet; the dotfiles README uses a **Related research**
   section. Each report also gets one contextual link where readers meet the
   feature, either a sentence such as "For design background, see the
   [keystroke overlay study](URL)." or a related-reading bullet.
3. **Report**: opens with a `[repo](implementing file) · YYYY-MM · Public research
edition` line and ends with related studies and
   `[All topics](<relative path to the index>)`.
4. **dev README**: its "Public repository research" section names each covered
   repository. Add a bullet when the index gains a heading.

## Link rules

- Public docs use full URLs,
  `https://github.com/bbugyi200/dev--research/blob/main/<path>`, so they render without
  SASE. Links inside the research repository stay relative.
- Link text names what the reader learns, never "here" or a bare filename.
- Links belong in prose or related-reading lists, not command blocks, warnings, numbered
  procedures, value tables, changelogs, or generated pages.
- Present research as design background. Current docs stay authoritative, and a
  historical test plan is not evidence that a release passed.
- Prefer a collection overview (`<topic>/<topic>.md`). Link a `__final` or perspective
  file only where a guide covers exactly its question.

## Repositories

The index headings are the authoritative list. This table records how to edit each one.

| Repository               | Open with                           | Branch   | Link locations                                                   |
| ------------------------ | ----------------------------------- | -------- | ---------------------------------------------------------------- |
| `bbugyi200/roost`        | `sase repo open gh:bbugyi200/roost` | `main`   | README **Documentation**; `docs/*.md`                            |
| `bbugyi200/nut` (`+nut`) | `sase repo open nut`                | `main`   | README **Docs**; hand-written `docs/*.md`, never generated pages |
| `bbugyi200/dotfiles`     | `sase repo open chezmoi`            | `master` | Root `README.md`, the feature manual; Prettier at 88 columns     |

## Triggers

- **New or extended report** about a public repository: add the index row, README route,
  contextual doc link, and report back-links in the same turn.
- **Doc or feature change** in a covered repository: check its index section, keep each
  research link beside the prose it supports, and link studies a new section covers.
- **Move, rename, or supersede**: leave a stub at the old path that links the new one
  (see the index's "Earlier filenames"), then update the index, the dev README, and
  every doc that names the old path. Search each opened checkout for it.
- **Delete**: remove the index row and every inbound link in the same turn.

Open each repository with `/sase_repo`, read reports with audited `sase artifact read`
([[sase_artifacts.md]]), follow each repository's own `AGENTS.md`, and give every
modified checkout a commit decision in `/sase_final`.

## Checks

1. Each research target matches a tracked path case-sensitively, in
   `git ls-tree -r --name-only origin/main` of the research checkout or, for a report
   added this turn, in the research diff being committed.
2. Each fragment matches the heading slug GitHub renders.
3. The diff adds no private destination, host detail, local path, or operational data.
4. `git diff --check` passes in every changed repository, plus that repository's
   formatter (dotfiles:
   `prettier --check --prose-wrap=always --print-width=88 README.md`).
