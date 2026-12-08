---
name: route
description: Decide whether a self-contained task should be done here, handed whole to the Codex CLI, or handed whole to the Antigravity CLI (Gemini), from how hard it is, how much quota each plan has left, and how soon each resets. Use when the user asks to route, delegate or offload a task, or to use up leftover quota on another plan.
argument-hint: "<task description>"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" *)
---

# Route a task

The task: $ARGUMENTS

## 1. Judge the difficulty yourself

- `hard`: design decisions, subtle bugs, many files, unclear requirements.
- `medium`: a clear change across a few files, tests to write.
- `easy`: mechanical edits, docs, renames, boilerplate, simple scripts.

## 2. Ask the router

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" route --difficulty <easy|medium|hard>
```

It prints the chosen plan, the reason, and for agy the reasoning effort (higher when Gemini has quota to spare). Add `--json` to see every candidate.

## 3. Act on the answer

- `claude`: do the task yourself in this session.
- `codex` or `agy`: hand over the **whole task** in one go. Write a brief to a file first: the goal, the files or folder, constraints, and what done looks like (how to check it). Then run, in the background if it may take long:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" run --to codex --cwd "<project folder>" --prompt-file "<brief file>"
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" run --to agy --difficulty <level> --cwd "<project folder>" --prompt-file "<brief file>"
```

`run` calls the official CLI as it is (`codex exec`, with no model chosen; `agy -p` with `--effort`). It refuses briefs under 40 characters and back-to-back runs, so do not split a task into many small calls.

4. When it finishes, read `answer_tail` and the log file it names, check the result in the project (diff, tests), and report to the user what was done and by which plan. If it failed, say so and offer to do it here.

## Rules

- One whole task per hand-off. Never use the other CLI as a model to answer your own sub-questions line by line.
- Never pass `-m` or a model to Codex.
- Never read or copy credential files (`~/.claude`, `~/.codex/auth.json`, `~/.gemini`).
- If the user said not to use a plan, add `--only` with the plans that are allowed.
