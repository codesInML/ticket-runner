# A stage's model chooses its CLI, and codex is the default backend

> ADR-0007 changed the Codex ticket review default to `gpt-6-luna`. The current Codex epic review defaults
> are `gpt-6.1-sol` and `gpt-6.2-sol`.

A run still has one backend, saved with the epic: its own CLI and account, and the source of its default
models. A stage whose model belongs to another CLI now runs on that CLI. A `claude-*` model, or the `sonnet`,
`opus` and `haiku` aliases, runs on Claude Code on the operator's subscription. A `gpt-*` model, or the `luna`,
`sol` and `terra` aliases, runs on Codex on their ChatGPT login. Anything else runs on the run's own backend.
CommandCode keeps the Claude model it offers itself (`claude`, `claude-sonnet-5-5`), so a commandcode run's old
settings run where they always ran. An alias is looked up in the run's own table first, then Claude's, then
Codex's.

Codex is the default backend of an epic's first run: `--workflow` is still required, and a backend saved with
an epic, or commandcode for an epic saved before backends were, still wins. Its defaults are:

| Stage | Model | Effort | CLI |
| --- | --- | --- | --- |
| Implement, fix, repairs, verify | `gpt-6-luna` | high | Codex |
| Ticket review (osmani) | `claude-haiku-5-5` | high | Claude Code |
| Epic review, verify repair review | `claude-sonnet-5-5` + `gpt-6.2-sol` | high | both |
| Launch plan | `gpt-6-luna` | low | Codex |
| Escalate | `gpt-6.1-terra` | high | Codex |

`sol` now means `gpt-6.2-sol`; `gpt-6.1-sol` remains reachable by its full ID.

The verify repair review is no longer the last epic reviewer's alone. Every epic reviewer reads the repair, in
turn and in its own fresh session; the first FAIL stops the rest and the epic needs a person, and the repair
counts as reviewed only when all of them pass it. Its saved record has its own `REPAIR_PROTOCOL`, so a repair
review from before is done again without re-running the whole epic review. The epic review's own repair round
(a person's commits after the review blocked) stays with the last reviewer.

## Why

The operator wants Codex's usage for the bulk of the work and a second model family reading every change: a
ticket review by Haiku of Luna's work, and an epic review in which Sonnet and Sol cross-examine each other
(ADR-0001's reason for two reviewers). With one CLI per run that was impossible on codex.

## Considered options

- **Codex-only reviewers on codex** (Sol reviewing Luna): keeps ADR-0003's one account per run, but the ticket
  review shares Luna's family and its blind spots, which the operator rejected.
- **Claude models only inside codex runs**: less to test, but an arbitrary limit; routing by model ID is the
  same code in every direction.
- **Resuming the epic reviewer's session for the repair review**: the repair comes minutes to hours later, past
  any prompt cache, so the first turn re-reads the whole epic-review context at full cost, and every later turn
  carries it. The reviewer that said SHIP would also judge a fix to its own verdict, and Claude Code keeps
  sessions per working directory, so the verify worktree may not find it. A fresh session reads only the repair.

## Consequences

- This amends ADR-0003 ("for every session") and ADR-0004: a run's backend is its default account, not its only
  one. Preflight, including `--dry-run`, checks the CLI and login of every backend a stage uses, and each
  session gets only its own CLI's environment: Claude Code sessions have Anthropic credentials stripped as in
  ADR-0004, and Codex sessions get the runner-owned `CODEX_HOME` as in ADR-0003.
- The protected paths are the union: on a codex run with Claude reviewers, `CLAUDE.md`, `CLAUDE.local.md` and
  `.claude/` join `AGENTS.md`, `AGENTS.override.md`, `.codex/` and `.agents/`, since either CLI's instructions
  could change what later sessions are told.
- Each session record names the backend that ran it, so `--resume` resumes a session only on its own CLI.
- A default codex run spends from both subscriptions; either one's usage limit or signed-out login stops the run
  as before, with that CLI's login hint.
