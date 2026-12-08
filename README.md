# Ticket runner

Run `bin/ticket-runner --help` for workflow, configuration, and resume options.

## Branches and the epic worktree

`ticket-runner 207 --branch feat/payments` merges #207's tickets into `feat/payments`, whatever you have checked
out. `--branch` is required on an epic's first run and saved with it, so later runs need only
`ticket-runner 207 --resume`; naming a different branch later is refused.

A branch that does not exist starts from the latest pull request target on origin, or from `--from <branch>`. One
that exists is used as it stands, and `--from` is refused; one only on origin gets a local copy, and one behind origin
fast-forwards. A local copy and an origin copy that have both moved on stop the run.

The pull request target is the first of `--pr-base`, `--from`, the config's `prBase`, and origin's default branch. It
is saved with the epic, and a later `--pr-base` naming another is refused.

| Command | Tickets merge into | Pull request goes to |
| --- | --- | --- |
| `--branch feat/payments` | `feat/payments` | `main` |
| `--branch feat/refunds --from feat/payments` | `feat/refunds` | `feat/payments` |
| `--branch feat/payments --pr-base develop` | `feat/payments` | `develop` |

Each epic runs in its own worktree at `.scratch/epics/<parent>`, so the folder you ran the command from is never
touched and several epics can run at once from it, each with its own lock and `--jobs` count. Commit epic-level fixes
in that worktree: git allows a branch to be checked out in only one place. The worktree is deleted when a run
succeeds, which frees the branch for you to check out; every commit stays on the branch, and a later run recreates it.
It stays while the run is waiting, after a failure or Ctrl-C, after `--only`, and while it holds uncommitted changes.

The project config is read from the epic branch when committed there, otherwise from your folder. Link files, dependency
directories and `serveEnv` come from your folder.

An epic part-way through from before epic worktrees still has its branch checked out in your folder. `--resume` asks
you to switch that folder to another branch once, then carries on; finished tickets, ticket worktrees and saved sessions
stay valid. A runner of that older version in the same checkout makes this one refuse to start, and the other way round.

## Unblocking

A ticket that ends `needs-human` or `awaiting-human` gets the `needs-human` label, and the run stays alive. Fix it in
its worktree (commit, finish any rebase), or answer on the issue, then remove the label: within about 30 seconds the
run continues that ticket as `--resume` would. Other tickets keep running meanwhile, its dependents stay held, and
a ticket that gets stuck again gets the label back. Closing the issue by hand also ends the wait.

The epic works the same way. When an epic stage ends `needs-human`, fix it (in the epic worktree, or the kept verify
worktree), then remove the label from the epic issue to run the stages again.

The run waits with no time limit and repeats what is waiting every 30 minutes. It exits once no ticket is running or
waiting and nothing further can start. Other endings such as `turn-cap` and `error` do not wait, and need `--resume`.
A usage limit or a signed-out login still stops the whole run. Ctrl-C while waiting is safe.

The label decides on restarts too: `--resume` continues a ticket whose label is gone, even if you removed it while
nothing was running, and waits on one that still has it. `--resume --only <n>` continues a ticket regardless, and
`--epic-only --force` runs the epic stages regardless. A label only counts as removed once the run has seen it on
GitHub, and an issue it cannot read counts as still blocked, so a failed update can never look like an unblock. A ticket
stuck before this existed gets its label on the first sync and then waits, even if you had already cleared it by hand.

## GitHub sync

Labels, closing tickets after SHIP, the findings and cost comments, and fix ticket links all go through one sync step,
about every 30 seconds and at startup. It compares what the saved state says GitHub should show with what GitHub last
confirmed, so only the current status is ever sent, a restart needs nothing special, and removing a label is never
undone. Network failures and GitHub outages keep retrying while work carries on; a real error such as a lost permission
is reported once and tried again next run. A run that ends tries for about 2 minutes more, lists anything still
unsent, and the next run of that epic sends it. Nothing syncs while no run is active.

A label missing from the repo is created, in a fixed colour, when it is being added, and dropped from the command when
it is being removed. A label that exists keeps its own colour and description.

## Escalation and self-verification

A ticket is stuck when its implementer ends NEEDS_HUMAN, BLOCKED or without a STATUS line, when its fix
round does, or when its ticket review still blocks after the fix round. Before it goes to a person, the
runner hands it once per kind (implement, review) to the escalation model (`--escalate-model`, env
`ESCALATE_MODEL`, default `terra` (`gpt-6.1-terra`) @ high on codex and `sonnet` @ medium on claude, `off` on commandcode). That
session runs in a fresh thread in the ticket's worktree with the earlier reports. It is told to fix the
problem, run the checks itself, and stop only for a decision that belongs to a person. A review escalation
is followed by one more review round with the same reviewer; a ticket still blocking after that needs a
human. Every re-review confirms the previous findings and draws new BLOCKING findings only from the
fix diff (since the commit the previous review read); older problems it notices are DEFERRED unless they
leave a criterion UNMET. After a person fixes a needs-human ticket in its worktree and unblocks it, the next review reads
their commits against the last review the same way. An escalation that ends NEEDS_HUMAN waits on the issue (`awaiting-human`) as before, and an
interrupted one resumes its own thread with `--resume`.

Every implement, fix and escalation prompt tells the session to run the ticket's Verification checks
itself, manual checks included, on the platform each one names. It also tells the session to report them
under `## VERIFICATION`. Set `appVerification` in `.agents/ticket-runner.json` to a doc saying how to run
the app (devices, scripts, test data) and every working prompt, and the verifier, points at it. The doc is
protected like the config, and ticket worktrees see it only if it is committed or listed in `linkFiles`.
`bin/ticket-runner` is the only command. `--backend` and `--workflow` (or `BACKEND` and `WORKFLOW`)
choose the agent CLI and skill set and are saved with the epic, so later runs need neither. `--workflow` is
required on an epic's first run; `--backend` defaults to `codex` there (the dry run and the run's first line say
`Backend: codex (default)`). An epic saved before backends were keeps running on `commandcode`. The command uses the `ticket_runner.py` entry point and requires the
adjacent `ticket_runner_lib` package.

## Backends

A run's backend (`--backend`, env `BACKEND`, default `codex`) is its own agent CLI and account, and sets its
default models. A stage whose model belongs to another CLI runs there instead (see Model routing below):

- `commandcode`: the `command-code` CLI (`COMMANDCODE_BIN`) and its models. Ticket reviews alternate
  over `minimax` (`minimax/minimax-m3.1-flash`) and `glm`, and `minimax` runs the verifier. Luna is
  refused on this backend, by alias or full ID, from any flag or variable; a ticket's saved Luna
  review moves to its current reviewer on its next round.
- `claude`: Claude Code (`CLAUDE_BIN`, default `claude`) on the operator's normal login and
  subscription. See `docs/adr/0004-*` for why.
- `codex`: the Codex CLI (`CODEX_BIN`, default `codex`) billed to the operator's ChatGPT subscription.

### Model routing

Each session runs on the CLI its model belongs to: a `claude-*` model (or `sonnet`, `opus`, `haiku`) on Claude
Code, a `gpt-*` model (or `luna`, `sol`, `terra`) on Codex, anything else on the run's own backend. CommandCode
keeps the Claude model it offers itself (`claude`, `claude-sonnet-5-5`). Aliases resolve in the run's own table
first, then Claude's, then Codex's, so `--epic-review-model opus,sol` works on a claude run. Preflight checks the
CLI and login of every backend a stage uses, the protected paths are the union of those backends' (so a codex run
with Claude reviewers also protects `CLAUDE.md`, `CLAUDE.local.md` and `.claude/`), and each session record names
the backend that ran it. The dry run marks a stage that runs off the run's backend (`on Claude Code`). See
`docs/adr/0006-*`.

### Codex on a ChatGPT subscription

Run `codex login` first. Preflight, including `--dry-run`, refuses unless the operator's
`$CODEX_HOME/auth.json` (default `~/.codex/auth.json`) reports `auth_mode: "chatgpt"`, the binary exists,
and every stage left on Codex names a `gpt-*` model. No API key is used. The default reviewers run on Claude
Code, so a default codex run also needs `claude auth login` (below). Before spawning children the runner removes
inherited `OPENAI_*` and `CODEX_*` variables; only sessions receive the runner-owned `CODEX_HOME` at
`<project root>/.scratch/codex-home`. Gates, installs and GitHub commands receive none of them.

The runner writes its own config, with memories and prompt history off, no notifications or configured
MCP servers, and no inherited model or effort. Its `auth.json` is a symlink to the operator's file so
rotating refresh tokens stay shared. A regular file at that destination is refused. Skills load from
`~/.agents/skills`; an explicit `AGENT_SKILLS_DIR` is linked into the runner home. Session transcripts
remain there for `--resume`. Browser verification receives Chrome DevTools configuration inline.

| Stage | Default model | Effort |
| --- | --- | --- |
| Implement, fix, integration repair, verify repair | `gpt-6-luna` | high |
| Ticket review (osmani) | `claude-haiku-5-5` (Claude Code) | high |
| Epic review, verify repair review | `claude-sonnet-5-5` (Claude Code) + `gpt-6.2-sol` | high |
| Verify | `gpt-6-luna` | high |
| Launch plan | `gpt-6-luna` | low |
| Escalate (a stuck ticket) | `gpt-6.1-terra` | high |

Aliases `luna` (`gpt-6-luna`), `sol` (`gpt-6.2-sol`) and `terra` (`gpt-6.1-terra`), the Claude aliases, or
full `gpt-*` and `claude-*` IDs work for every stage; flags and environment variables override defaults.
`gpt-6.1-sol` remains available by its full ID. Luna accepts low/medium/high/xhigh/max; Sol and Terra also
accept ultra. Sonnet and Sol cross-examine each other's epic review findings; Sol, the last reviewer, takes
the epic review's own repair round. A verify repair is reviewed by both, Sonnet first: each must pass it, and
the first FAIL stops the rest and needs a person. Ticket review on Haiku gives Luna's work a second model
family; naming `luna` there brings back the yellow shared-blind-spot warning.

The runner counts completed tool items and terminates the process group at the stage's turn cap.
The resulting `turn-cap` is retryable: `--resume` continues the same thread with a fresh count.
A ChatGPT usage limit stops every ticket and reports the reset time when available; wait for access,
then `--resume`. Signed-out or expired/revoked logins stop the run with `codex login`, then `--resume`.
Request rate limits, overloads and server errors leave only that session retryable as `provider-error`.

Costs are tokens and time only, with no dollar amount in state, the graph or the tables posted with
`--post-costs`. Budget variables ending in `_MAX_BUDGET_USD` are ignored. Input, cached input and output
tokens are saved; displayed totals add input and output (cached input is already included in input).
Resumed thread totals subtract usage already recorded. `AGENTS.md` and `AGENTS.override.md` at every
depth, `.codex/` and `.agents/` join the protected paths: main-worktree changes stop the run, and ticket
diffs touching them never integrate. Saved-backend rules also apply to codex. See `docs/adr/0003-*`.

### Claude Code on a subscription

Run `claude auth login` first. Preflight, including `--dry-run`, runs `claude auth status` as a session
would and refuses unless it reports `loggedIn` with `authMethod: "claude.ai"`, the binary exists, and
every stage names a Claude model (`sonnet`, `opus`, `haiku` or a full `claude-*` ID). No API key is used.
Each session's environment has every inherited Anthropic credential, token handoff, provider switch and
`CLAUDE_CONFIG_DIR` removed, and a session whose init reports any `apiKeySource` but `none`, or another
API provider, stops the run before its first API call.

Sessions run on the operator's own `~/.claude`, because the login lives in the macOS Keychain, tied to
that config directory. They read the global `CLAUDE.md` and skills and appear in the operator's history.
Only user settings load (`--setting-sources user`), so project settings cannot replace the account or
endpoint. `--strict-mcp-config` leaves out configured MCP servers, the verifier's browser server is passed
inline, and inline settings turn off commit attribution and auto-memory. CLAUDE.md and CLAUDE.local.md at
every project depth and `.claude/` join the protected paths, since Claude Code reads them.

| Stage | Default model | Effort |
| --- | --- | --- |
| Implement, fix, integration repair, verify repair | `haiku` | high |
| Ticket review (osmani) | `sonnet` | medium |
| Epic review, repair review | `opus` | high |
| Verify | `haiku` | high |
| Launch plan | `haiku` | high |
| Escalate (a stuck ticket) | `sonnet` | medium |

Costs are tokens and time, with no dollar amount in state, the graph or the tables posted with
`--post-costs`, and a resumed session's earlier usage is subtracted. A spent usage limit stops every ticket
and reports the reset time when the session gave one; wait for it, then `--resume`. A signed-out or expired
login stops the run with `claude auth login`, then `--resume`. Other rate limits and overloads end only
the session, as `provider-error`.

An epic saved on the removed `claude-api` backend continues only once `--backend` names its new one, since
its account changes. Its part-way tickets start fresh sessions in their kept worktrees, as the old config
directory's sessions cannot be resumed.

## Code layout

- `cli.py`: argument parsing, startup validation, and exit handling.
- `runner.py`: shared state, locks, file protection, and stage orchestration.
- `scheduling.py`: concurrent scheduling, dependency waits, and interruption.
- `tickets.py`: individual ticket implementation and lifecycle.
- `worktrees.py`: provisioning, integration, gates, and conflict repair.
- `agents.py`: agent sessions on the run's backend, their cost, and logged shell processes.
- `backends.py`: each backend's CLI argv and environment, event stream, and session outcome.
- `prompts.py`: stage prompts and skill guidance.
- `review.py`: ticket reviews and their fix round.
- `epic_review.py`: the epic review: reviewers, cross-examination, fix tickets, the follow-up
  review, and closing sub-tickets.
- `verification.py`: command and runtime checks, repairs, and reports.
- `shipping.py`: launch plans, pushes, pull requests, and CI-gated merges.
- `sync.py`: keeping GitHub in step with saved state, and watching for an unblock.
- `epic_branch.py`: setting up the epic branch before a run starts.
- `config.py`, `github.py`, and `graph.py`: configuration validation, issue
  discovery, and dependency graph operations.
- `settings.py`, `display.py`, `processes.py`, and `text.py`: defaults and shared
  terminal, process, and parsing helpers.

These modules live in `ticket_runner_lib`. `Runner` composes the workflow classes;
it owns their shared state and synchronization. The workflow classes group methods
by responsibility without introducing separate copies of runner state. Helper
modules do not import the workflow classes.

## Tests

To move an epic to another backend while tickets are part-way through (for example when one account's
tokens run out), pass the new `--backend` with `--switch-backend` and `--resume`. Those tickets keep their
worktrees and commits but start fresh sessions, since one CLI cannot resume another's.

Run `python3 -m unittest discover -s tests -q`. The integration suite uses
temporary git repositories and fake GitHub, CommandCode, Claude Code and Codex executables. Runtime
verification tests also start a temporary server on localhost.

## Integration and recovery guarantees

The runner holds one lock per epic before reading saved state or discovering issues.
Every ticket with commits runs the configured gate before integration, including tickets
whose base has not moved. A ticket that ends STATUS=COMPLETE with no commits and a clean
worktree has nothing to integrate: it is done at once, without a ticket review or gate,
and its worktree and branch are removed as after a merge. An implement session whose
final report lacks the STATUS line is resumed once and asked for only that line; a
second miss needs a human. A ticket review that ends without its VERDICT line, and an
epic reviewer or ticket writer whose report lacks its end line, get the same single nudge. Gates and verification commands must leave tracked code and
HEAD unchanged; new unignored files created by verification commands are kept for
inspection and require a human. Ignore intentional build artifacts in the project.
Runtime artifacts already present when the verifier starts may remain untracked in
the disposable verification worktree. Ignore uploads, logs, and other app artifacts
that checks can create later: newly appearing unignored files cannot be distinguished
from verifier edits, so the runner preserves them and requires inspection.

Verification repairs and human commits in a kept verification worktree require a
passing gate for the exact commit and effective command before merging. A failed
gate is retried on resume. Unexpected edits are preserved rather than discarded.
The runner itself is protected when it lives inside the target repository.

Cached verification fingerprints the epic commit, effective configuration and gate,
ticket Verification sections, parent checkpoints, and hashes of local linked/env
files. Changed runtime inputs invalidate verification and the launch plan, even at
unchanged HEAD. The epic review separately fingerprints the parent and ticket requirements
and the epic base; changing these invalidates completed and unfinished reviews. Accepted
repair reviews extend SHIP coverage independently of temporary verification state. Env values are never stored in fingerprints or logs.
The verifier reports every stable check ID from `checks.md` exactly once, with a
result and evidence; missing, duplicate, or contradictory results require inspection.

Shipping refreshes a saved pull request's state and commit from GitHub. Closed
unmerged requests require reopening; requests on a different commit require
inspection. Readiness probes obey the remaining timeout, and process groups are
terminated on completion, timeout, or interruption, including background descendants.

State writes remain immediate and atomic for recovery. A local benchmark of 200
writes measured about 1.0 ms/write for 10 records and 1.4 ms/write for 100 records;
there was no evidence that sacrificing immediate checkpoints would help.

## Epic review guarantees

The epic review runs before verify. Each reviewer's findings carry stable IDs, and every
cross-examination or self-check must answer each ID it is given exactly once; the runner,
not a model, decides which findings are confirmed, disputed or withdrawn. Only confirmed
blocking findings become fix tickets, and only the runner files them, with a marker in each
body so a retry finds an issue it already filed instead of filing it twice. One follow-up
review reads only the fix diff; anything still blocking needs a human. When that person commits
fixes on the epic branch and unblocks the epic, the next run of the stages gives their commits (since the fix tickets) a repair review by
the last reviewer instead of a fresh review of the whole epic: each open finding FIXED or NOT FIXED,
plus anything those commits broke. It repeats for each later commit until it says SHIP, and only a
branch that no longer contains the fix tickets, or changed requirements or reviewers, start over. A
verify repair after SHIP gets a repair review too, and `--merge` accepts a head only through that
chain. See
`CONTEXT.md` for the vocabulary and `docs/adr/0001-*` for why.

