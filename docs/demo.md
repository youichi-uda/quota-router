# 手元での動作記録 / Local demo (2026-12-08)

環境: Windows 11、Claude Code 2.1.339（Claude Ultra）、codex-cli 0.155.1（ChatGPT Pro）、agy 1.4.2（Google AI の個人プラン）、Python 3.14.7。プラグインはインストールせず、`--plugin-dir D:/dev/quota-router/quota-router` で読み込んだ。作業用のフォルダは `D:/dev/quota-router-demo`（リポジトリの外）。

## 0. 検証

```
$ claude plugin validate --strict .               → ✔ Validation passed（marketplace）
$ claude plugin validate --strict ./quota-router  → ✔ Validation passed（ディレクトリ向けの検査も指摘なし）
$ python -m unittest discover tests               → Ran 16 tests … OK
```

## 1. ステータスラインから Claude の残りを取る

`~/.claude/settings.json` は変えず、このセッションだけ [demo-settings.json](demo-settings.json) を `--settings` で渡して対話の Claude Code を 1 回起動し、1 往復した。

```
claude --plugin-dir D:/dev/quota-router/quota-router --settings D:/dev/quota-router/docs/demo-settings.json "Reply with the single word: ok"
```

ステータスラインの表示は `7d 44% left`。書き出された `~/.quota-router/claude.json` は次の 1 行だけで、セッション ID や作業フォルダなどは含まれない。

```json
{"observed_at": 1796734510.21, "seven_day": {"used_percentage": 56, "resets_at": 1797224400}}
```

このときは Claude Code から `five_hour` が来なかったので、5 時間枠の行は出ていない。

## 2. `/quota`

```
$ claude -p --plugin-dir D:/dev/quota-router/quota-router "/quota-router:quota"
```

| サービス | 枠 | 残り | リセットまで | 確度 | 取得元 |
|---|---|---|---|---|---|
| Claude | weekly | 44% | 5日16時間 | 高（0分前） | status line (rate_limits) |
| Codex | weekly | 42% | 3日19時間 | 高（0分前） | Codex CLI session log |
| Gemini (agy) | weekly | 99% | 6日23時間 | 高（0分前） | agy -p /usage |
| Gemini (agy) | 5h | 99% | 4時間51分 | 高（0分前） | agy -p /usage |

- Codex: 最後に Codex を使った時点の値。そのあとの利用は数えていない

Claude は表のあとに「期限前の余りはない。いちばん早く切れるのは Gemini の 5h 枠」と添えた。

## 3. 振り分け（`/quota-router:route`）

### 1 回目: 失敗を見つけて直した

```
$ cd D:/dev/quota-router-demo
$ claude -p --plugin-dir D:/dev/quota-router/quota-router "/quota-router:route In the current folder … create wordfreq.py … plus test_wordfreq.py … Done means: python -m unittest passes. …"
```

- Claude が難しさを `easy` と判断した。router は agy を選んだ（残り 99%、`--effort high`）。
- agy は `status: SUCCESS` で終了コードは 0 だったが、ファイルは何もできていなかった。JSON の `denied_actions: [{"action": "command"}]` によると、`--mode accept-edits` では headless のときにコマンドの実行が自動で拒否される。
- 直したこと:
  - agy のモードの既定を「CLI の既定」にした（`--mode` を付けない）。agy の CLI 単体で、既定のモードなら headless でもテストを実行できることを確かめた。
  - `denied_actions` があって返答が空のとき、または返答そのものが空のときは `ok: false` にして、理由を返すようにした。テストも追加した。

### 2 回目: agy に丸ごと渡す

同じ指示をもう一度実行した。

- router: `agy`（残り 99%、effort high）。
- `quota-router run --to agy` が 82 秒で終わった（終了コード 0）。
- agy が `wordfreq.py` と `test_wordfreq.py` を作った。手元で `python -m unittest` を実行し、`Ran 10 tests … OK` を確認した。
- 利用記録 `~/.quota-router/usage.jsonl` に 1 行が残った。

```json
{"provider": "agy", "seconds": 82.1, "exit": 0, "effort": "high", "usage": {"input_tokens": 20401, "output_tokens": 5301, "thinking_tokens": 2089, "cache_read_tokens": 91656, "total_tokens": 25702}, "status": "SUCCESS", "ok": true}
```

### Codex に丸ごと渡す

```
$ quota-router route --difficulty medium --only codex
route: codex  (42% left (reserve 10%))
$ quota-router run --to codex --cwd D:/dev/quota-router-demo "In this folder, add a file README.md that explains how to run wordfreq.py and its tests …"
```

- 30.6 秒で `ok: true` になり、README.md ができた。
- 実際に実行したコマンドは次のとおり（記録の先頭行）。モデルは指定していない。

```
codex.CMD exec --cd D:\dev\quota-router-demo --sandbox workspace-write --skip-git-repo-check -
```

### 歯止め

```
$ quota-router run --to agy "fix it"
→ "task text is very short; hand over a whole task (goal, files, what done looks like), not single lines"
$ quota-router run --to codex "Add a CHANGELOG.md …"   （Codex への前回の実行から 120 秒たっていない）
→ "last codex run started under 120s ago"
```

## 4. 急がない作業の行列

```
$ quota-router queue add --title "wordfreq: add --json output" --difficulty easy --cwd D:/dev/quota-router-demo "…"
{"added": "44c378", "pending": 1}
$ quota-router queue drain
nothing to drain: no plan has quota that expires soon, or the queue is empty
```

既定では、36 時間以内にリセットされる枠しか対象にならない。今回はどの枠もそれより先にリセットされるので、何もしないのが正しい。消化の実行まで確かめるため、この 1 回だけ `~/.quota-router/config.json` に `{"horizon_hours": 168}` を置き、確かめたあとで消した。

```
$ quota-router queue drain
- 44c378 wordfreq: add --json output -> agy (effort high)  [98% resets unused within 168h; 98% left (reserve 10%); effort high]
(plan only; add --execute to run the codex/agy ones)
$ quota-router queue drain --execute
  result 44c378: {"ok": true, "log": "…/runs/20261208-220127-agy.log"}
$ quota-router queue list --all
| 44c378 | done | easy | wordfreq: add --json output | D:\dev\quota-router-demo |
```

agy が `--json` を加えた。`python -m unittest` は `Ran 12 tests … OK`、`python wordfreq.py README.md --json` は `[["to", 5], ["python", 3], …]` を出した。

## まだ確かめていないこと

- marketplace から入れた場合の動作（今回は `--plugin-dir` だけ）。macOS・Linux での動作。
- Claude Code が `five_hour` を送ってきたときの表示（テストでは確認済み、実データではまだ）。
- Claude に割り当てた行列の作業（スクリプトは実行せず、セッションに任せる）の通しの動作。
- Codex の値は、最後に Codex を使った時点のもの。Codex を長く使っていないと確度が「低」になる。
