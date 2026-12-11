# Ticket review on codex defaults to Luna

> Amends ADR-0006: the codex ticket review default moves from `claude-haiku-5-5` on Claude Code back to
> `gpt-6-luna` on Codex. The current Codex epic review defaults are `gpt-6.1-sol` and `gpt-6.2-sol`.

On `--backend codex`, an osmani ticket review now runs on `gpt-6-luna` at high effort, in its own fresh
Codex session, by the operator's choice (2026-12-10). This decision changed only the ticket review default.

## Consequences

- The ticket reviewer and the implementer share a model family. Preflight prints the yellow
  `ticket review shares gpt-6-luna with the implementer` warning on every default osmani codex run, by
  design: it keeps the trade-off visible.
- Ticket reviews spend Codex usage. The default epic reviewers also run on Codex.
- `--ticket-review-model haiku` (or `TICKET_REVIEW_MODEL=haiku`) restores ADR-0006's cross-family ticket
  review. A re-review keeps the model saved with the ticket, so tickets already reviewed by Haiku stay on Haiku.
