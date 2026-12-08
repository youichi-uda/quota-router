# 規約の確認 / Terms check (2026-12-08)

一次資料だけを見て、quota-router が「何をしてよくて、何をしないか」を決めた記録。引用は短く、出典の URL と日付を付ける。規約は変わるので、公開前と大きな改訂のあとに見直すこと。

This file records which primary sources were read and what quota-router does and does not do because of them. Quotes are short. Re-check before each release.

## 結論 / Summary

| やること | Claude (Anthropic) | Codex (OpenAI) | agy (Google) | 判断 |
|---|---|---|---|---|
| 残りの量を読む | ステータスラインに渡る `rate_limits` を使う（公式機能） | 公式 CLI が自分で書くセッション記録の `rate_limits` 行だけを読む | 公式 CLI の `/usage` を呼ぶ（モデル呼び出しなし） | 作る |
| 作業を他社 CLI に渡す | 禁止の記述なし。ただし相手の規約を守ること（AUP） | `codex exec` はスクリプトから使う公式の手段 | 改訂後の規約で `agy -p` を別のハーネスから呼ぶことが明示的に許可 | 作る（作業を丸ごと渡す形だけ） |
| 認証情報に触れる | OAuth を他で使う・集める・中継するのは禁止 | `auth.json` はパスワード扱い | OAuth トークンを公式ランタイムの外で使うのは禁止 | 作らない。どれも開かない |
| 生のモデルの代理・枠の共有・複数アカウント | 転売・代理・共有は禁止 | 共有・転売・レート制限の回避は禁止 | 「raw model proxy」、共有・プールは禁止 | 作らない |
| 無人の常時自動実行 | 「ordinary, individual usage」が前提 | API キーを勧める | 記述なし | 作らない（常駐・cron なし。消化は本人が起動し、件数に上限） |

## Anthropic

出典:

- Consumer Terms of Service — https://www.anthropic.com/legal/consumer-terms （2025-10-08 発効）
- Usage Policy — https://www.anthropic.com/legal/aup （2026-11-12 発効）
- Claude Code: Legal and compliance — https://code.claude.com/docs/en/legal-and-compliance （日付表示なし、2026-12-08 閲覧）
- Claude Code: Status line — https://code.claude.com/docs/en/statusline （日付表示なし、2026-12-08 閲覧）
- Help Center「Using Claude Code with your Pro or Max plan」 — https://support.claude.com/en/articles/11145838 （2026-10-30 更新）

要点:

- ステータスラインの `rate_limits` は公式に文書化された値。Pro・Max・Ultra の契約者にだけ、最初の応答のあとに渡される。→ 残りの量はここから取る。
- Consumer Terms §3 は自動化を原則禁止するが、「where we otherwise explicitly permit it」の例外がある。Claude Code のステータスライン・プラグイン・スキルは公式機能なので、その範囲で使う。
- Legal and compliance: 定額プランの上限は「ordinary, individual usage」を前提にしている。→ 常駐ループや cron は作らない。消化は本人が `/quota-router:backlog` で起動し、1 回の件数に上限を付けた。
- Legal and compliance: 開発者は「collect, store, or intermediate Claude.ai credentials」してはならない。→ `~/.claude` の認証情報・OAuth トークンは読まない・保存しない・中継しない。ステータスラインのスクリプトは stdin の JSON から `rate_limits` の 4 つの値だけを書き出す。
- Usage Policy: 「Resell, proxy, or otherwise provide access to Claude」は禁止。他のサービスの規約や制限の回避もしてはならない。→ 生のモデルの代理にしない。Codex・agy はそれぞれ本人のアカウントで、それぞれの規約に従って使う。
- 複数アカウントで上限を回避することを名指しした条文は見つからなかったが、「Intentionally bypass … restrictions」に当たるので作らない。

## OpenAI Codex

出典:

- Terms of Use — https://openai.com/policies/terms-of-use/ （2026-01-01 発効）
- Usage Policies — https://openai.com/policies/usage-policies/ （2026-11-20 発効）
- Codex: Non-interactive mode — https://learn.chatgpt.com/docs/non-interactive-mode （developers.openai.com/codex から公式リダイレクト、日付表示なし）
- Codex: Authentication — https://learn.chatgpt.com/docs/auth （日付表示なし）
- Codex: Pricing — https://learn.chatgpt.com/docs/pricing （日付表示なし）
- Help Center「Using Codex with your ChatGPT plan」 — https://help.openai.com/en/articles/11369540 （2026-12 上旬更新）

要点:

- Non-interactive mode: `codex exec` は「run Codex from scripts」ための公式の手段で、保存済みの ChatGPT ログインをそのまま使う。→ 作業は `codex exec` に丸ごと渡す。モデルは指定しない（`-m` も `-c model=` も付けない）。
- Authentication: `~/.codex/auth.json` は「like a password」として扱う。→ 開かない。
- Terms of Use: 認証情報の共有、レート制限の回避、サービスの転売は禁止。→ 枠の共有・複数アカウントの切り替えはしない。
- Terms of Use は出力の「programmatically extract」を禁じるが、公式の `--json` / `-o` 出力は文書化された使い方。→ 公式 CLI が返す結果だけを使い、ChatGPT の画面を読み取るようなことはしない。
- 残りの量の公式の見方は `/status`、Settings > Usage、App Server の `account/rateLimits/read`。→ 今回は公式 CLI が自分で書くセッション記録（`~/.codex/sessions/**/rollout-*.jsonl`）の `rate_limits` 行だけを読む。記録の形式は文書化されていないので、確度は「最後に Codex を使った時点」と表示する。読めなければ「不明」。

## Google Antigravity (agy)

出典:

- Antigravity Additional Terms — https://antigravity.google/terms （日付表示なし。改訂前の文面は Wayback の 2026-11-30 07:40 UTC、改訂後は 2026-12-01 17:13 UTC の写しで確認。11/30 の改訂と合う）
- Antigravity FAQ — https://antigravity.google/docs/faq （日付表示なし、改訂後の文面）
- Headless mode — https://antigravity.google/docs/cli/headless/
- `/usage` — https://antigravity.google/docs/cli/commands/usage/
- `--effort` — https://antigravity.google/docs/cli/commands/effort/
- Generative AI Prohibited Use Policy — https://policies.google.com/terms/generative-ai/use-policy （2024-12-17 更新）
- Gemini CLI terms & privacy — https://github.com/google-gemini/gemini-cli/blob/main/docs/resources/tos-privacy.md （2026-04-10 最終更新、改訂前の古い文面）

要点:

- 改訂後の §6 は、公式の agy を「calling it as a tool or subagent from another harness」として使うこと、「headless mode」で使うことを認めている。FAQ も `agy -p` を別のハーネスから呼ぶことを認めている。→ `agy -p` に作業を丸ごと渡す。
- 同じ §6 が禁じるのは、OAuth トークンなどを「outside the official Antigravity runtime」で使うこと、agy を「raw model proxy for an external agent loop」にすること、権利を「sharing, pooling, or reselling」すること。→ 認証情報は開かない。1 行ずつ投げ込む使い方を避けるため、40 文字未満の依頼は断り、同じ CLI への実行は 120 秒空け、1 時間 6 回までにした。
- `--effort` は headless でも使える公式フラグ。`xhigh` はそれを持つモデルだけ。→ Gemini に余りがあるときだけ `high` / `xhigh` を付ける。
- `/usage`（別名 `/quota`）はモデルグループごとの 5 時間枠と週の枠の残りとリセット時刻を返す。`agy -p "/usage" --output-format json` はモデルを呼ばずトークンも使わない（手元の 1.4.2 で確認、`usage` は 0 トークン）。→ これを使い、結果を 5 分キャッシュする。
- 残るリスク: 改訂前（2026-11-09、11-16）のフォーラムで、Google の担当者が「別ベンダーのツールから `agy -p` を呼ぶのは §6 違反」と答えている。改訂後にこれを取り消す投稿は見つからなかった。自動の検出が新しい規約に合わせて変わったかも分からない。README に明記し、agy への引き渡しは本人が設定で止められるようにした（`--only` / 設定で外す）。
- 複数アカウントや大量の自動リクエストを名指しした条文は見つからなかった。改訂前の担当者の回答は「アカウントの切り替えでレート制限を回避するのは不可」。→ しない。

## このプラグインが守ること / Hard rules in the code

1. `~/.claude` の認証情報、`~/.codex/auth.json`、`~/.gemini` の認証情報を開かない。
2. モデルの API を直接呼ばない。他社には公式 CLI（`codex exec`、`agy -p`）で作業を丸ごと渡す。
3. Codex にモデルを指定しない。
4. 枠を他人と共有しない、複数アカウントを扱わない、ネットワークに何も送らない（公式 CLI 自身の通信を除く）。
5. 常駐しない。消化は本人が起動し、1 回に各サービス 1 件・合計 3 件まで。
