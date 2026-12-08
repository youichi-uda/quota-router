---
name: backlog
description: Keep a queue of tasks that can wait, and spend quota that would otherwise reset unused by running them on the plan that is about to reset. Use when the user wants to add a non-urgent task, list the queue, or use up leftover quota before a reset.
argument-hint: "add <task> | list | drain"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" *)
---

# Backlog of tasks that can wait

Request: $ARGUMENTS

## add

Turn the request into a self-contained brief (goal, files or folder, constraints, how to check it is done), save it to a file, judge the difficulty (`easy` / `medium` / `hard`), then:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" queue add --title "<short title>" --difficulty <level> --cwd "<project folder>" --prompt-file "<brief file>"
```

## list

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" queue list
```

## drain (spend leftover quota before it resets)

1. Show the plan first. It only picks plans whose quota resets within the horizon (36 hours by default) with at least 20% left, one task per plan, three at most:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" queue drain
```

2. Show the plan to the user and ask before running it. On a yes:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" queue drain --execute
```

Codex and agy tasks run one after another through their official CLIs. A task assigned to `claude` is not run by the script: do it yourself in this session, then mark it with `queue done <id>`.

3. Check each result (log file, diff, tests) and report what was done, by which plan, and what failed.

Other commands: `queue done <id>`, `queue reopen <id>`, `queue rm <id>`, `log`.

Do not set this up to run on a timer or unattended: the user starts each drain.
