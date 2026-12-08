# Quota Router

**English** | [日本語](#日本語)

A free plugin for Claude Code. It shows what is left on **your own** Claude, Codex and Gemini (Antigravity CLI, `agy`) plans in one table, and hands whole tasks to the plan whose quota would otherwise reset unused.

- `/quota-router:quota` — remaining quota, time to reset and how sure each number is, for all three plans.
- `/quota-router:route <task>` — decides from task difficulty, remaining quota and time to reset whether the task is done here, given to `codex exec`, or given to `agy -p`. When Gemini has quota to spare it runs at a high reasoning effort (`--effort high` / `xhigh`).
- `/quota-router:backlog add | list | drain` — a queue of tasks that can wait. `drain` runs them on the plans that reset soon, so leftover quota is not wasted.

Made by [abyo software](https://abyo.net), the makers of the **MCP Pro** series ([Godot MCP Pro](https://godot-mcp.abyo.net/), [GIMP MCP Pro](https://gimp-mcp.abyo.net/), Blender MCP Pro and more — see [abyo.net](https://abyo.net)).

### What it does not do

It is built to stay inside each vendor's terms (sources in [docs/tos.md](docs/tos.md)):

- It never reads, stores or forwards credentials: not `~/.claude`, not `~/.codex/auth.json`, not the Gemini sign-in.
- It never calls a model API. Other plans get **whole tasks** through their official CLIs (`codex exec`, `agy -p`). It is not a model proxy.
- It never passes a model to Codex.
- One person, one account per plan. No sharing, pooling or switching accounts.
- No daemon or timer. You start each drain; it runs at most one task per plan and three in total, and refuses tiny briefs and back-to-back runs.

Each vendor can change its terms. Google staff said on the forum in November 2026, before the 2026-11-30 revision, that calling `agy -p` from another vendor's tool broke §6; the revised terms now allow headless use as a tool or subagent. If you want to be careful, leave `agy` out with `--only claude codex`.

### Install

```
/plugin marketplace add abyo-software/quota-router
/plugin install quota-router@quota-router
```

Needs Python 3.9+ on PATH. Codex and agy are optional; a plan whose CLI is missing is shown as unknown and never chosen.

### Set up the status line (for Claude's numbers)

Claude Code gives remaining quota only to status line scripts, and a plugin cannot set the status line itself, so add it by hand. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" paths` in Claude Code (or ask Claude to) to get the full path of `statusline.py`, then put this in `~/.claude/settings.json`:

```json
{
  "statusLine": {
    "type": "command",
    "command": "python \"C:/Users/you/.claude/plugins/.../quota-router/scripts/statusline.py\""
  }
}
```

Already have a status line? Keep it and chain it: `"command": "python \".../statusline.py\" --then \"bash ~/.claude/my-statusline.sh\""`.

The script keeps only `rate_limits.five_hour` and `rate_limits.seven_day` (used percentage and reset time) in `~/.quota-router/claude.json`. Claude Code sends them only on Pro / Max / Ultra plans and only after the first reply of a session.

### Where the numbers come from

| Plan | Source | Confidence |
|---|---|---|
| Claude | the `rate_limits` values Claude Code passes to the status line | high if under 15 min old, medium under 3 h, then low |
| Codex | the `rate_limits` lines the Codex CLI writes to its own session log (`~/.codex/sessions`) | as of your last Codex run; use since then is not counted |
| Gemini (agy) | `agy -p /usage --output-format json`, which costs no tokens; cached 5 min | high |

When a reset time has passed, the window is shown as refilled (estimate). Anything that cannot be read is shown as unknown.

### Settings

Optional `~/.quota-router/config.json` (defaults shown in `scripts/qr.py`): `horizon_hours` (36), `min_leftover_pct` (20), `reserve_pct` per plan, `max_drain` (3), `min_seconds_between_runs` (120), `max_runs_per_hour` (6), `codex_sandbox` (`workspace-write`), `agy_mode` (none = the CLI default), `agy_model` (none).

### License

MIT. Not affiliated with Anthropic, OpenAI or Google.

---

## 日本語

Claude Code 用の無料プラグインです。**自分の** Claude・Codex・Gemini（Antigravity CLI、`agy`）の残りの量を 1 つの表で見られ、リセットまでに使い切れない分があるサービスへ作業を丸ごと回します。

- `/quota-router:quota` — 3 社の残り、リセットまでの時間、数字の確度。
- `/quota-router:route <作業>` — 作業の難しさ、残りの量、リセットまでの時間から、ここでやるか、`codex exec` に渡すか、`agy -p` に渡すかを決めます。Gemini に余りがあるときは高い推論レベル（`--effort high` / `xhigh`）で動かします。
- `/quota-router:backlog add | list | drain` — 急がない作業の行列。`drain` はリセットが近いサービスで実行し、余りを無駄にしません。

作者は [abyo software](https://abyo.net)。**MCP Pro** シリーズ（[Godot MCP Pro](https://godot-mcp.abyo.net/)、[GIMP MCP Pro](https://gimp-mcp.abyo.net/)、Blender MCP Pro ほか、一覧は [abyo.net](https://abyo.net)）も作っています。

### しないこと

各社の規約の範囲に収まるように作っています（出典は [docs/tos.md](docs/tos.md)）。

- 認証情報を読まない・保存しない・中継しない。`~/.claude`、`~/.codex/auth.json`、Gemini のログイン情報のどれも開きません。
- モデルの API を直接呼ばない。ほかのサービスには公式 CLI（`codex exec`、`agy -p`）で**作業を丸ごと**渡します。モデルの代理にはなりません。
- Codex にモデルを指定しない。
- 1 人・各サービス 1 アカウントだけ。共有・プール・アカウントの切り替えはしません。
- 常駐やタイマーはなし。消化は本人が起動し、1 回に各サービス 1 件・合計 3 件まで。短すぎる依頼や連続実行は断ります。

規約は変わります。2026-11-30 の改訂より前の 11 月に、Google の担当者はフォーラムで「別ベンダーのツールから `agy -p` を呼ぶのは §6 違反」と答えていました。改訂後の規約は、ツールやサブエージェントとしての headless 利用を認めています。慎重に使うなら `--only claude codex` で agy を外してください。

### 入れ方

```
/plugin marketplace add abyo-software/quota-router
/plugin install quota-router@quota-router
```

PATH に Python 3.9 以上が必要です。Codex と agy はなくても動き、CLI がないサービスは「不明」と表示されて選ばれません。

### ステータスラインの設定（Claude の残りを取るため）

Claude Code が残りの量を渡すのはステータスラインのスクリプトだけで、プラグインからはステータスラインを設定できません。手で設定します。Claude Code で `"${CLAUDE_PLUGIN_ROOT}/scripts/quota-router" paths` を実行して（Claude に頼んでも可）`statusline.py` のフルパスを調べ、`~/.claude/settings.json` に書きます。

```json
{
  "statusLine": {
    "type": "command",
    "command": "python \"C:/Users/you/.claude/plugins/.../quota-router/scripts/statusline.py\""
  }
}
```

すでにステータスラインがある場合は、`--then` でつなげば今の表示を残せます: `"command": "python \".../statusline.py\" --then \"bash ~/.claude/my-statusline.sh\""`。

スクリプトが `~/.quota-router/claude.json` に残すのは `rate_limits.five_hour` と `rate_limits.seven_day`（使った割合とリセット時刻）だけです。Claude Code がこの値を送るのは Pro / Max / Ultra の契約で、セッションの最初の応答のあとだけです。

### 数字の出どころ

| サービス | 取得元 | 確度 |
|---|---|---|
| Claude | Claude Code がステータスラインに渡す `rate_limits` | 15 分以内は高、3 時間以内は中、それより古いと低 |
| Codex | Codex CLI が自分のセッション記録（`~/.codex/sessions`）に書く `rate_limits` 行 | 最後に Codex を使った時点の値。そのあとの利用は数えない |
| Gemini (agy) | `agy -p /usage --output-format json`（トークンを使わない）。5 分キャッシュ | 高 |

リセット時刻を過ぎた枠は、回復したと推定して表示します。読めない値は「不明」と表示します。

### 設定

`~/.quota-router/config.json` は任意です（既定値は `scripts/qr.py`）。`horizon_hours`（36）、`min_leftover_pct`（20）、サービスごとの `reserve_pct`、`max_drain`（3）、`min_seconds_between_runs`（120）、`max_runs_per_hour`（6）、`codex_sandbox`（`workspace-write`）、`agy_mode`（なし = CLI の既定）、`agy_model`（なし）。

### ライセンス

MIT。Anthropic・OpenAI・Google とは関係ありません。
