---
name: atta-ticket
description: "Trigger: crear ticket para atta, issue para la fábrica, planear tarea para atta, atta ticket. Turn a planning conversation into a GitHub issue the Atta colony can build."
metadata:
  author: esneyder
  version: "1.0"
---

## Activation Contract

Use when the person wants a task, feature or fix written as an issue for Atta's factory. The
Exploradora accepts an issue only when "done" is unambiguous; this skill makes it so before the
issue exists.

## Hard Rules

- Write the issue in Spanish (neutral, tú) with `assets/ticket.md`; never skip a section.
- Describe the problem and the expected behaviour, never the implementation (no files, functions
  or steps to follow unless the person demands them as a constraint).
- 2 to 4 acceptance criteria. Each one is a standalone, checkable sentence with a concrete input
  and its expected result; exact texts go in «…». The Guía copies them verbatim.
- One small pull request per issue. If it is bigger, propose splitting it and create one issue
  per slice, with `Depende de #n` between them.
- Never create, label or edit an issue without showing the final draft and getting an explicit
  yes. Never add the queue label (`atta`) or move a board card to «Ready» unless the person says
  so in this conversation: that gesture is what authorizes the factory to spend.
- No secrets, credentials or personal data in the issue.

## Decision Gates

| Situation | Action |
|---|---|
| Outcome or "done" unclear | Ask at most 3 short questions, then wait |
| A product choice is open | Ask; never pick for the person |
| `gh` fails with 403/404 | Report the active account (`gh auth status`) and stop |
| A similar open issue exists | Show it and ask: update it, or create a new one |

## Execution Steps

1. Confirm the target repo: `gh repo view --json nameWithOwner`.
2. Clarify the outcome, the criteria and what stays out. Read only the code needed to make the
   criteria concrete and true to the current behaviour.
3. Look for duplicates: `gh issue list --state open --search "<keywords>"`.
4. Fill `assets/ticket.md`; propose a short imperative title.
5. Show title and body; wait for an explicit yes or edits.
6. Create it: `gh issue create --title "<title>" --body-file <tmp file>`, the file in the OS temp dir.
7. Ask whether to queue it now. Only on yes: `gh issue edit <n> --add-label atta` (or the
   project's `labels.queue` from `atta/config.json`).

## Output Contract

Return the issue URL, whether it was queued, and any follow-up issues proposed.
