# DataDesk Progress Log

How we run sessions — read this at the start of every session.

## Session ritual

1. **Resume**: read this file (last session entry + next task) and `docs/roadmap.md`.
2. **Read**: open the blueprint at the task's line range. Read it together, explain concepts. No skipping.
3. **Check understanding**: answer the blueprint's knowledge-check questions (or 2–3 questions I ask) before writing code.
4. **Build**: code file-by-file, every line explained. Small steps, run as we go.
5. **Verify**: tests/evals for the task pass.
6. **Record**: tick the roadmap checkbox, append a session entry below, `git commit`.

Rules:
- Reading tasks ≈ 1 session. Build tasks may span 2–3 sessions — split at natural boundaries and note the stopping point.
- Never start coding a task whose blueprint reading isn't done.
- If a session goes sideways, write down where we stopped; the next session resumes from this file, not from memory.

## Session commands

- **Start**: say `start session` (or paste the kickoff prompt below in a fresh chat).
- **End**: say `end session` — the agent runs tests, ticks the roadmap checkbox, appends a log entry (incl. exact stopping point if mid-task), and git commits.
- Anytime: `why?`, `explain this line`, `slow down`, `quiz me`, `I type, you review`.

## Kickoff prompt (paste into a new session)

> Read docs/progress.md and docs/roadmap.md in /Users/parthagrawal99/Desktop/datadesk.
> Continue with the next unchecked task. Follow the working agreement in the roadmap:
> read the referenced blueprint lines first, explain, then code line-by-line with tests.
> No script dumps. Update the roadmap checkbox and progress log when done.

## Task status

Current phase: **0 — Project setup**
Next task: **0.1 — Repo scaffold**

## Session log

<!-- Append entries below. Template:

### Session N — YYYY-MM-DD — Task X.Y
- Read: blueprint L####–#### (key ideas: ...)
- Built: files touched, what each does
- Verified: tests/evals run + result
- Stopped at: (if mid-task, exact stopping point)
- Next: task X.Z
-->
