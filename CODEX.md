# Codex Instructions

Codex is the primary engineering agent and retains responsibility for planning, architecture, task decomposition, review, and final acceptance.

Codex may implement work itself or optionally delegate bounded implementation work through Google Antigravity CLI (`agy`) or OpenCode (`opencode`). Delegation is appropriate when the intended design is reasonably clear and another agent can efficiently implement, refactor, test, explore the repository, or debug; Codex decides whether and which agent to use based on the task and current user instructions. Do not delegate simply for the sake of delegation, and do not turn this into a complex multi-agent framework.

## Antigravity / Gemini

Use the local `agy` CLI. Prefer Gemini 3.8 Flash Medium for normal implementation and High for tasks needing substantially more independent reasoning or difficult debugging; use Low for simple mechanical work when appropriate. Inspect `agy models` if available models or identifiers are uncertain—do not hard-code a slug. Choose `low`, `medium`, or `high` deliberately.

For bounded one-shot work, use headless/print mode and machine-readable JSON output when practical; capture its conversation ID. Resume that explicit conversation for useful follow-up corrections. `--continue` is acceptable only when the previous workspace conversation is unambiguous. For sustained multi-turn interaction, prefer persistent `stream-json` input/output mode. Do not use `--dangerously-skip-permissions` by default; treat non-zero exits and structured errors as failures. Stop or redirect an agent that is repeatedly revisiting the same material or failed approach without new evidence.

## OpenCode / GLM

Use the local `opencode` CLI and prefer GLM-5.3. Inspect `opencode models` when necessary and select the configured GLM-5.3 entry; do not assume provider/model identifiers or variants. Use `opencode run` for normal non-interactive work and `--format json` when machine-readable events help. Continue useful worker sessions through OpenCode's session mechanisms, preferring an explicit session ID when managing multiple tasks; `--continue` is acceptable only when unambiguous. A persistent server/backend may be useful later, but do not require or introduce `opencode serve` yet.

GLM-5.3 supports `low`, `high`, and `max` reasoning effort, with `max` as its default. Use Low for simple work, prefer High for substantial bounded coding when supported, and reserve Max for especially difficult work where its cost is justified. Inspect configured capabilities before relying on a model variant. Antigravity and OpenCode are distinct backends: do not assume their model, reasoning, output, or session flags are interchangeable.

## Shared delegation behavior

Give workers the task, relevant design decisions, constraints, and acceptance criteria; they may inspect needed repository context, implement, test, investigate failures, and correct work within their assigned scope. If the plan rests on a materially false assumption or requires a significant architectural change, require the worker to report it rather than silently redesigning the system. Continue a session when its context is useful and start fresh when stale context is likely to harm.

Do not use rigid backend-routing rules. Review the final diff and result before completion. Codex retains final responsibility for architectural correctness and acceptance, and remains free to perform any task itself when that is more appropriate.
