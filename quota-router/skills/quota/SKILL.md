---
name: quota
description: Show how much is left on the user's own AI plans (Claude, Codex, Gemini via agy), when each window resets, and how sure the numbers are. Use when the user asks about remaining quota, usage limits or reset times.
argument-hint: "[--refresh]"
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" *)
---

# /quota

Run this and show the table it prints, unchanged:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" status --lang ja $ARGUMENTS
```

Use `--lang en` instead of `--lang ja` when the user writes in English.

Then add at most three short lines:

- Which plan has quota that resets unused soon (the "期限前の余り" / "Expiring unused" notes), and that `/quota-router:backlog` can spend it.
- If a row says 不明 / unknown, say why in one line from the notes (for Claude: the status line script is not set up yet; see the plugin README).
- Confidence: 高/high = read in the last 15 minutes, 中/medium = within 3 hours, 低/low = older. Codex numbers are as of the last Codex run.

Do not read any credential file to fill in a gap. Unknown stays unknown.
