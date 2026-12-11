# Ticket runner

Runs a GitHub epic's sub-tickets in parallel through coding agents, then takes the integrated epic through
its review, verification and shipping before a person merges it.

## Work

**Epic**:
The parent GitHub issue and the branch its tickets integrate into; the unit the runner reviews, verifies and
ships.
_Avoid_: Spec (for the branch), feature

**Epic branch**:
The branch an epic's tickets integrate into, named once and saved with the epic.
_Avoid_: Active branch, merge target

**Epic worktree**:
The epic branch's own working copy for the life of a run, apart from the operator's folder.
_Avoid_: Main worktree (for this copy)

**PR target**:
The branch an epic's pull request goes to, saved with the epic.
_Avoid_: Base branch, merge target

**Ticket**:
A sub-issue of the epic that one agent implements in its own worktree and the runner integrates into the
epic branch.
_Avoid_: Task, slice, sub-ticket (in prose)

**Fix ticket**:
A ticket the epic review files to fix its confirmed blocking findings; it runs through the same pipeline as
any other ticket.
_Avoid_: Repair ticket, follow-up ticket

**Workflow**:
The skill set an epic's prompts follow: pocock or osmani.

**Backend**:
A run's own agent CLI and account, and the source of its default models: commandcode, claude (Claude Code on
the operator's subscription), or codex (the Codex CLI on the operator's ChatGPT subscription; the default). A
stage whose model belongs to another CLI runs on that one (docs/adr/0006-*).
_Avoid_: Engine, harness, provider

## Waiting on a person

**Unblock**:
A person removing `needs-human` from a ticket or epic issue, which the waiting run takes as its cue to continue that issue.
_Avoid_: Resume (the operator restarting a run), retry

**Sync**:
The run comparing what its saved state says GitHub should show with what GitHub last confirmed, and sending the difference.
_Avoid_: Retry queue, outbox

## Stages

**Epic stages**:
Everything after the tickets: epic review, verify and ship, each pinned to the epic head it judged.
_Avoid_: Final stages, post-ticket stages

**Ticket review**:
A read-only review of one ticket's diff by a different model family, before it integrates (osmani only). On
codex it is Luna in a fresh session by default (same family as the implementer, see ADR-0007); on claude it is, by default, Sonnet reviewing Haiku's work.

**Epic review**:
The review of the whole epic diff by one or two reviewers, ending in SHIP or in fix tickets.
_Avoid_: Final review

**Cross-examination**:
The epic review round in which each reviewer answers every one of the other reviewer's findings with
evidence; with one reviewer, the reviewer re-checks its own.

**Follow-up review**:
The epic review round after the fix tickets integrate: it reads only the fix diff and marks each confirmed
finding fixed or not.

**Ticket writer**:
The epic reviewer that turns confirmed blocking findings into fix ticket drafts; the runner files them.

**Verify**:
The stage that runs the project's verify commands and runtime checks against the epic tip.

**Verify repair**:
The single agent that fixes a failed verify in the verify worktree.

**Repair review**:
A review of only a repair's diff. The verify repair's is read by every epic reviewer in turn, each in a fresh
session, and extends the epic review's SHIP to the repaired head only when all of them pass it. A person's
commits on the epic branch after the epic review blocked are read by the last reviewer alone, which marks each
open finding fixed or not and ships when nothing still blocks. It never re-reviews the whole epic.

**Launch plan**:
The runner-pasted section of the pull request covering the pre-launch checklist, risk and rollback.

**Ship**:
The stage that writes the launch plan, pushes the epic branch and opens its pull request.

## Findings

**Finding**:
One problem an epic reviewer reports, with a stable ID (such as D1 or G2) and a file and line.

**Confirmed**:
A finding the other reviewer (or, alone, the reviewer itself) backed with evidence; a confirmed blocking
finding becomes part of a fix ticket.

**Disputed**:
A finding the other reviewer rejected with evidence; it never blocks and is reported for a person to read.

**Deferred**:
A real defect the epic does not own; it never blocks and is posted on the epic.

**Withdrawn**:
A finding its own reviewer retracted during cross-examination.
