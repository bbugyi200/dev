# dev

This is the Structured Agentic Software Engineering (SASE) project for Bryan's
open-source and personal software-development work that has no dedicated project of its
own: one-off fixes, tooling and machine questions, research, and small side projects.
SASE agents launched with the `+dev` project tag work here, in isolated workspace clones
of this repo.

## How this relates to `~/bob/dev.md`

- `~/bob/dev.md` is the `dev` area note in Bryan's Bob (Bugyi's Obsidian) vault. It
  records what needs doing and why: tasks, statuses, schedules, Work Log entries, and
  linked `ref/chat/…` reference notes. Dev project notes hang off it through
  `parent: "[[dev]]"`.
- This repo is where agents do that work. It holds agent context (`sase/memory/`) and
  SASE configuration. Changes are committed in the repository being changed. Separate
  repositories called sidecars store plans, tracked work items (beads), research reports,
  and published agent records.
- Bryan still starts the loop by hand, and the `#bob` macro from
  [sase-bob](https://github.com/bobs-org/sase-bob) names the agent on the task:
  1. A task lands in `dev.md`.
  2. Bryan launches an agent with `sase run "+dev #bob(dev:<block-id>) …"`, binding the
     launch to its Bob task. `bob` links the task line to a Bob-owned agent note
     (`[[agents/<YYYY>/<name>|🤖 <name>]]`), raises the task to In Progress, and stamps
     a "picked up" Work Log entry. An agent launched without `#bob` is bound afterward
     with `sase bob bind dev:<block-id> <agent>`.
  3. The agent works in an isolated workspace clone of this repo, and its plans, beads,
     and research go to the sidecars. It never edits the vault.
  4. The outcome renders through the agent link. The agent ends with a `bob-return`
     block, the macro records it on the agent note, and in Obsidian a chip after the
     link shows the agent's state: `● 12m` while it runs, `✓ review · 3` once it returns
     with three pieces of evidence. Only Bryan settles the task.

- This project began as the `dev.md` task `^dev-sase-project` (completed 2026-11-08).
- The vault is not in this repo; it syncs separately through `bob vault-sync`.

```mermaid
---
title: "How do Bob notes, SASE projects, and GitHub repos connect?"
---
flowchart TB
  subgraph VAULT["Bob vault"]
    direction TB
    DEVMD["**dev.md**<br/>dev area note"]
    BOBMD["**bob.md**<br/>bob-cli project note"]
    SASEMD["**sase.md**<br/>sase project note"]
  end
  subgraph PROJECTS["SASE projects"]
    direction TB
    PDEV["**+dev**<br/>this project"]
    PBOB["**+bob-cli**<br/>vault tooling"]
    PSASE["**+sase**<br/>agent framework"]
  end
  subgraph REPOS["GitHub repos"]
    direction TB
    RDEV["**bugyi-life/dev**<br/>public, this repo"]
    RBOB["**bobs-org/bob-cli**<br/>public CLI"]
    RSASE["**sase-org/sase**<br/>public framework"]
  end
  DEVMD -->|"parent of"| BOBMD
  DEVMD -->|"parent of"| SASEMD
  DEVMD -->|"work runs in"| PDEV
  BOBMD -->|"work runs in"| PBOB
  SASEMD -->|"work runs in"| PSASE
  PDEV -->|"lives in"| RDEV
  PBOB -->|"lives in"| RBOB
  PSASE -->|"lives in"| RSASE
  classDef focus fill:#E8F1FB,stroke:#3B78C2,stroke-width:1.5px,color:#0F2E52
  classDef outcome fill:#E7F5EC,stroke:#2E7D4F,stroke-width:1.5px,color:#123D24
  classDef muted fill:#F3F4F6,stroke:#6B7280,stroke-width:1.5px,color:#1F2937
  class DEVMD,BOBMD,SASEMD focus
  class PDEV,PBOB,PSASE outcome
  class RDEV,RBOB,RSASE muted
  style VAULT fill:none,stroke:#3B78C2
  style PROJECTS fill:none,stroke:#2E7D4F
  style REPOS fill:none,stroke:#6B7280
```

_Each Bob note tracks work for one SASE project, and each SASE project lives in one
GitHub repo; dev work without its own project stays in `+dev`._

## Related projects

| Project   | Bob note                   | Repository                                                                                    | How it relates to `dev`                                                                                                                                              |
| --------- | -------------------------- | --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `bob-cli` | `~/bob/bob.md` (`bob-cli`) | [bobs-org/bob-cli](https://github.com/bobs-org/bob-cli) ([docs](https://bobs-org.github.io/)) | The CLI that owns the vault `dev.md` lives in (capture, tasks, refs, sync, `bob query`). Agents here read `dev.md` through it. Tool changes go to `+bob-cli`.        |
| `sase`    | `~/bob/sase.md`            | [sase-org/sase](https://github.com/sase-org/sase) ([docs](https://sase.sh/))                  | The agent framework that runs this repo (workspaces, memory, plans, beads, sidecars). Framework changes go to `+sase`.                                               |
| `fleet`   | `~/bob/fleet.md`           | [bugyi-life/fleet](https://github.com/bugyi-life/fleet) _(private)_                           | Private companion project for host config, fleet monitoring, and work whose transcripts or outputs must stay private. Host-config and private work go to `+fleet`.   |

> [!NOTE] **`bugyi-life/fleet` is a private repository.** Readers without access
> will see a GitHub `404` if they follow links to it — it holds host-specific
> configuration, operational logs, and personal SASE transcripts that cannot be
> published. Public design write-ups distilled from that work live in
> [Public repository research](#public-repository-research).

Bob is where dev work is _tracked_, and sase is how it gets _done_. This repo is the
meeting point for dev work too small or too varied for its own repo.

## Choosing a project

- Changing the `bob` CLI or vault tooling → `+bob-cli`.
- Changing SASE itself → `+sase`.
- Changing checked-in config for Bryan's machines → `+fleet`.
- Work whose prompts, transcripts, or outputs must stay private (personal accounts,
  the Spotify library, mail) → `+fleet`
  ([bugyi-life/fleet](https://github.com/bugyi-life/fleet), private). Every `+dev`
  prompt, transcript, plan, bead, and research report is published, so `sase spotify`
  refuses `+dev` agents.
- Anything else under the dev area (one-off fixes, questions, research, small side
  projects) → `+dev`.
- When a `dev.md` task grows into its own project, it gets a Bob project note with
  `parent: "[[dev]]"` and usually its own repo and SASE project.

## Public repository research

The [research index](https://github.com/bugyi-life/dev--research/blob/main/202612/public_repositories.md)
collects the design choices, alternatives, and tests behind eight public repositories.

- **[sase](https://github.com/sase-org/sase)** covers which agents hear a change to a
  bead, and why only one of them returns the task.
- **[Roost](https://github.com/bbugyi200/roost)** covers bounded closed-lid sessions,
  recovery, and the [v0.1.0 acceptance matrix](https://github.com/bugyi-life/dev--research/blob/main/202612/roost_v0_1_0_supervised_followthrough.md).
- **[nut](https://github.com/bbugyi200/nut)** covers UPS monitoring, configuration
  review, and restart evidence. The CLI has its own `+nut` project.
- **[dotfiles](https://github.com/bbugyi200/dotfiles)** covers recording, keyboard
  overlays, screenshot annotation, clipboard delivery, and connectivity indicators.
  Its linked checkout is called `chezmoi`.
- **[snipstop](https://github.com/bbugyi200/snipstop)** covers the
  [shared snippet engine design](https://github.com/bugyi-life/dev--research/blob/main/202612/snipstop_shared_snippet_engine/snipstop_public_design.md),
  scoped YAML 1.2 host profiles, UTF-16 golden vectors, and VS Code export.
- **[bob-cli](https://github.com/bobs-org/bob-cli)** covers resolving agent evidence
  against hosted repositories and storing verified, pinned links as renderer-owned
  suffixes in Bob notes.
- **[bob-plugins](https://github.com/bobs-org/bob-plugins)** covers reading an agent's
  plan, changing its decisions, and approving it inside the Agent Card in Obsidian.
- **[sase-bob](https://github.com/bobs-org/sase-bob)** covers the
  [design of the agent loop](https://github.com/bugyi-life/dev--research/blob/main/202612/bob_sase_agent_loop/bob_sase_agent_loop_public_design.md),
  enriching agent evidence during harvest, and repairing existing links with a
  dry-run-first relink command.

From `+dev`, start with the index and use the report paths it lists.

```sh
sase artifact read research:202612/public_repositories.md "Find public design research"
```

Keep machine-specific configuration, logs, and live acceptance records in the private
project. Use synthetic examples when writing public reports.

## Repository layout

| Path                                                   | What it is                                                                                                                                                                                                  |
| ------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`sase/sase.yml`](./sase/sase.yml)                     | Project config: marks this repo as SASE-managed; its `plans`, `beads`, `agents`, and `research` sidecars are public. Bead attachment bytes go to `dev--attachments` (public) or `dev--attachments-private`. |
| `sase/memory/`                                         | Agent context; the `sase_memory_read` and `sase_memory_write` skills govern reads and edits.                                                                                                                |
| [`AGENTS.md`](./AGENTS.md), [`CLAUDE.md`](./CLAUDE.md) | Generated agent instructions; regenerated by `sase memory init`, not edited directly.                                                                                                                       |
| `sase/task_types.json`, `sase/artifact_relations.json` | Generated catalog snapshots of task types and artifact link relations.                                                                                                                                      |
| `sase/repos/`                                          | Gitignored local repository checkouts. `sase repo list` reports the resolved locations, including sidecars stored elsewhere.                                                                                |

## Getting started

In an installed, configured SASE environment with the `dev` project registered and
enabled, run these commands in your terminal. The first starts a background agent and
returns; the second opens the terminal UI's Agents tab to follow the run:

```sh
sase run "+dev Summarize this repository; do not change files."
sase tui -t agents
```

Agents: follow [AGENTS.md](./AGENTS.md). Readers: start with
[the sase docs](https://sase.sh/) and [the bob docs](https://bobs-org.github.io/).
