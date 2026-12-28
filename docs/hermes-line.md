# Hermes Agent × LINE — 部署與驗證

整理自 Hermes 官方文件（2026-10-27 讀取）：https://hermes-agent.nousresearch.com/docs/user-guide/messaging/line
LINE 端的帳號建立、憑證取得見 [line-setup.md](line-setup.md)。

## 0. 架構一句話

LINE → 公開 HTTPS（tunnel）→ Mac 上的 Hermes gateway（預設 port 8646，路徑 `/line/webhook`）。
只推播（cron）不需要 tunnel；要在 LINE 裡跟小鳥對話才需要。

## 1. 設定

`~/.hermes/config.yaml`：

```yaml
gateway:
  platforms:
    line:
      enabled: true

# 可選：讓「慢回應按鈕」可靠觸發，抑制會吃掉 reply token 的中間訊息
display:
  interim_assistant_messages: false
  platforms:
    line:
      tool_progress: off
```

`~/.hermes/.env`（值從 juju 的 `.env` 來）：

```env
LINE_CHANNEL_ACCESS_TOKEN=
LINE_CHANNEL_SECRET=
LINE_ALLOWED_USERS=<U...>          # 逗號分隔
LINE_ALLOWED_GROUPS=<C...>         # 家庭群組，撈到再填
LINE_HOME_CHANNEL=<U...>           # cron 與通知的預設目的地，只能一個
# LINE_PUBLIC_URL=https://<tunnel>  # 只有傳圖片／語音／影片才需要
```

至少要設一個 allowlist；`LINE_ALLOW_ALL_USERS=true` 只准開發時用。

也可以用 `hermes gateway setup` 選 LINE 走引導式設定。

## 2. 存取控制怎麼運作

文件原文的行為：

| 來源 | 行為 |
|---|---|
| 1:1 私訊（`U`） | 文件寫「回應每一則訊息」——實測時要確認 `LINE_ALLOWED_USERS` 是否真的擋得住陌生人 |
| 群組（`C`）／多人聊天室（`R`） | 只回應 allowlist 裡的 |
| 未授權來源 | log 出現 `LINE: rejecting unauthorized source`，裡面帶來源 ID——**這就是撈 Group ID 的方法** |

沒有配對／審核流程；文件也沒說被拒絕的人會不會收到回覆。

原始碼補充（v0.22.5，`plugins/platforms/line/adapter.py` 的 `_allowed_for_source`）：私訊檢查 `LINE_ALLOWED_USERS`，陌生人會被擋；群組與聊天室只檢查 `C`／`R` ID 本身，**不看是群裡哪個人說的**。上面第 4 節的反向測試仍要做，確認實際行為與原始碼一致。

## 2.1 權限決定（2026-10-27）

群組圖片：adapter 先下載圖片至既有媒體快取；mention gate 不對單獨圖片呼叫模型，僅為已授權且有明確 LINE userId 的傳送者，保留同群組最近圖片的記憶體索引 10 分鐘。傳送者在期限內說「小鳥幫我看剛剛的圖」才附上圖片交給模型；索引使用一次後移除、重啟後消失。10 分鐘限制不代表 adapter 圖片檔也在 10 分鐘後刪除。訊息需含「圖／照片」及「看／讀／分析」等詞。不同人或群組不可互取。功能需重啟 gateway，並以真實 LINE 群組測試驗證。

LINE 用 Hermes 預設的全套工具（含 terminal、file、browser），本人私訊與家庭群組都允許。

已知且接受的取捨：

- 家庭群組加進 `LINE_ALLOWED_GROUPS` 後，**每位成員**都能叫小鳥執行指令
- `/approve` 不檢查是誰按的（`gateway/slash_commands.py` 的 `_handle_approve_command`），群組任何人都能核准危險指令，也能用 `/yolo` 關掉確認
- 工具只能按平台設定（`platform_toolsets`），不能按人或按聊天室區分

保留的防線：

- `approvals.mode: manual`：危險指令一律停下等 `/approve`（不用預設的 `smart`，它要靠 OpenRouter 的輔助模型判斷，這裡沒有 OpenRouter）
- `LINE_HOST=127.0.0.1`：webhook 預設聽所有網路介面，改成只聽本機，經 tunnel 進來
- 不設 `LINE_ALLOW_ALL_USERS`

### 群組只在被 @ 時回應

Hermes 的 LINE adapter 沒有 `require_mention`（只有 Telegram、Signal 有），允許的群組裡每句話都會丟給模型。
本 repo 的 plugin `hermes/plugins/line-mention-gate/` 掛在 `pre_gateway_dispatch` 補上：

- 群組／聊天室：LINE 原始事件 `message.mention.mentionees[].isSelf` 為真才放行，並去掉開頭的 `@小鳥`（所以 `@小鳥啾啾 /approve` 可用）；其餘直接略過，不呼叫模型
- 私訊不受影響
- 要在 LINE 輸入框打 `@` 從名單點選小鳥，才是真正的 mention
- 文字開頭觸發（2026-10-29）：新版 LINE PC 不能 @ 官方帳號，所以訊息**開頭**是 `小鳥`、`啾啾`、`小鳥啾啾`（前面可加 `@`／`＠`，後面可接空白或 `，：、！`）也放行，並去掉這個稱呼再交給模型。句中出現不算（「今天小鳥好可愛」會略過）
- 核准指令免叫小鳥（2026-10-29）：群組裡整句是 `/approve`、`/approve session`、`/approve always`、`/deny`（不分大小寫）直接放行；是否授權仍由 gateway 檢查。注意：純文字的「好／確認」核准在群組仍要加 `小鳥` 開頭，否則會被略過
- @All 不算叫到小鳥（LINE 的 @All 沒有 `isSelf`）
- 群組訊息存檔（2026-11-02）：允許群組裡的每則文字訊息（不管有沒有叫小鳥）都寫進 `$HERMES_HOME/group-logs/<chat_id>/<YYYY-MM-DD>.jsonl`（時間、user_id、文字），不呼叫模型。給每晚 21:30 的「群組接送異動掃描」cron 用：前置腳本沒訊息就 `{"wakeAgent": false}` 不花錢，有異動才私訊使用者確認，沒異動回 `[SILENT]`。私訊不存

安裝（symlink，`hermes update` 不會蓋掉）：

```bash
ln -sfn ~/dev/juju/hermes/plugins/line-mention-gate ~/.hermes/plugins/line-mention-gate
hermes plugins enable line-mention-gate
# 重啟 gateway
```

2026-10-27 實測：群組未 @ 的兩則被略過、@ 的一則放行並回覆。

### 核准提示與硬性禁止（2026-10-28）

- `display.language: zh-hant`：核准提示改繁中；等核准時直接回「好／確認／批准／👍」即同意，「不／取消／👎」即拒絕（`gateway/run_busy.py` 的 `_route_plaintext_approval_while_busy`）。回其他話會被當成插話（`/steer`）排隊，不算核准，5 分鐘後逾時拒絕
- `approvals.deny`：43 條 fnmatch 規則（不分大小寫、會先還原 `r\m` 這類混淆），符合就直接拒絕，`/approve`、`/yolo`、`mode: off` 都放不行（`tools/approval_floors.py`）。涵蓋：
  - Documents／Desktop／Downloads／Pictures／Movies／Music／iCloud（Mobile Documents）／Library/CloudStorage 底下的 `rm`、`find -delete`（含先 `cd` 再 `rm` 的寫法）
  - `rm -r ~`、`$HOME`、`/Users`；`diskutil erase/partition/reformat`、`mkfs`、`dd of=/dev/`、`tmutil delete`
  - 讀 SSH 私鑰、`security find-*-password`／`dump-keychain`
  - `git push --force`／`-f`；`hermes config set approvals/security`（不讓小鳥自己拆防線）
  - `hermes gateway restart/stop`：小鳥在對話中重啟自己會死結（重啟要等進行中的對話結束，而那則對話在等重啟指令），2026-10-28 卡過一次、新訊息全回 `runtime_draining`，最後用 `launchctl kickstart -k gui/$(id -u)/ai.hermes.gateway` 解開
  - 任何碰到 `.hermes/.env` 的指令：不讓小鳥用 terminal 改授權名單或讀金鑰（寫檔工具本來就擋 `.env`）。加人由本人在 Mac 上改
- 已知限制：只管 terminal 指令；小鳥的寫檔工具覆蓋檔案、`execute_code` 寫 Python 刪檔都不經過這份清單。真正的保險是備份（這台 Mac 目前**沒有** Time Machine）

考慮過但沒採用（2026-10-28）：群組裡只認本人核准的 plugin、`HERMES_WRITE_SAFE_ROOT` 限制寫檔範圍、terminal 改跑 Docker。

考慮過但沒採用：開第二個 LINE 官方帳號＋第二個 Hermes profile，家人用的小鳥只給 `web`／`memory`／`todo`／`skills`，本人專用的才能動 Mac。哪天想收緊權限，從這條路改。

## 2.2 模型（2026-11-03 魂轉 GPT）

原本是 `anthropic / claude-opus-5-5`（API key，11/14 到期、額度剩約 US$20），改成 ChatGPT 訂閱：

```yaml
model:
  default: "gpt-6.1-terra"
  provider: "openai-codex"        # base_url: https://chatgpt.com/backend-api/codex
fallback_providers:               # 主模型失敗（限速、錯誤、授權失效）才切
  - provider: anthropic
    model: claude-haiku-5-5       # Claude key 到期後自然失效
```

- 帳號：公司 UCLIT 工作區（ChatGPT Business，資訊室共用帳號）。訂閱額度用完是限速，不另計費；工作區「加購點數」要保持關閉才不會吃公司點數
- **UCLIT 已取消續約，2027-05-01 停用**，之前要搬（公司續約／個人 ChatGPT Plus／個人 API key）
- 隱私：Business 管理員看不到對話內容；對話紀錄存在 Mac 本機 `~/.hermes/state.db`
- 選 terra 不選 sol：怕額度用太快；不夠聰明再換 `gpt-6.1-sol`，常被限速就換 `gpt-5.6-luna`。不要選 `-900k`（小鳥 5 萬 token 就壓縮，用不到長上下文）
- 輔助任務（壓縮、看圖）沒設，`auto` 在沒有 OpenRouter／Nous 時跟主模型走，所以也是 GPT

### 兩組帳號（2026-11-17）

共用帳號的 Session 額度（5 小時視窗）常被同帳號其他用途吃滿，小鳥自己每天只有 5–33 次呼叫卻被連帶限速。額度是**各帳號分開算**的，所以加第二組憑證：

```
openai-codex (2 credentials):
  #1  chatgpt-primary      id=f69390 priority=0   ← 先用（和外泌體助理同一個使用者）
  #2  openai-codex-oauth-1 id=d187be priority=1   ← 備援（資訊室共用帳號）
```

- 加法：`hermes auth add openai-codex --browser --priority 0 --label chatgpt-primary`，之後 `launchctl kickstart -k gui/$(id -u)/ai.hermes.gateway`
- 第一組用完（限速）才換第二組；兩組都屬 UCLIT 工作區，2027-05-01 一起停
- `chatgpt-primary` 和外泌體助理（profile `exosome`）是同一個使用者，額度兩邊共用；各自一份 OAuth 授權，互不影響
- 查額度（唯讀，不呼叫模型）：`hermes usage --provider openai-codex --json`，只顯示目前排第一那組
- **不要把另一個 profile 的 `auth.json` 憑證複製過來**：Codex refresh token 一次性輪替，兩處各存一份會互相作廢。要共用就各自登一次
- 重啟後 LINE 可能先報 `Could not bind LINE webhook on 127.0.0.1:8646`（舊行程還沒放掉 port），30 秒後 reconnection watcher 會自己接回，看到 `✓ line reconnected successfully` 即可

登入踩坑：

- `hermes auth add openai-codex` 預設走裝置代碼，UCLIT 選了會「請聯絡工作空間管理員以啟用裝置代碼驗證」。admin.openai.com 工作區設定裡「啟用 Codex、Excel、PowerPoint 和 Word 的裝置代碼登入」打開後仍然不行
- 改用 **`hermes auth add openai-codex --browser`**（PKCE，回呼 `localhost:1455`），選 UCLIT 一次成功。同意畫面的「個人帳戶」是同一個登入底下的免費空間，不要選
- `hermes model` 要真的終端機（Terminal.app），在 Claude Code 的 `!` 裡會報「requires an interactive terminal」
- 換完要 `launchctl kickstart -k gui/$(id -u)/ai.hermes.gateway`，log 出現 `Model context warmed: gpt-6.1-terra` 才算數

## 2.3 上下文壓縮與「小鳥變慢」（2026-11-17）

症狀：小鳥偶爾某一則要等一分多鐘才回，而且越來越久。

量測（`~/.hermes/logs/agent.log`）：

- 模型本身沒變慢：`API call #` 的 latency 中位數兩週都在 3–7 秒
- 慢的是**上下文壓縮**：對話累積到 `compression.threshold_tokens: 50000` 附近，Hermes 先把舊對話摘要一次，這一步卡住當下那則回覆。log 關鍵字 `compression_attempt`，看 `total_duration_ms`
- 單次壓縮耗時：11/03–04 是 40–58 秒 → 11/08 80 秒 → 11/13 85 秒 → 11/16 97 秒 → 11/17 98 秒
- 主要 session（`20261102_161837_…`）從 11/02 活到 11/17，已經摘要再摘要好幾輪；Hermes 核心不再定時重置 session，只有 `/new`、`/reset` 才會開新的

處理第一步（11/17 已做）：壓縮跟主模型走（見 2.2），預設推理深度太高，調低：

```yaml
auxiliary:
  compression:
    reasoning_effort: "low"
```

- 設定檔自動重載，不用重啟；備份 `~/.hermes/config.yaml.bak-20261117`，不滿意刪掉這段即可
- 效果待驗證：等下一次壓縮看 `total_duration_ms` 有沒有降下來

查最近幾次壓縮耗時：

```bash
grep -h compression_attempt ~/.hermes/logs/agent.log | python3 -c "
import sys,json
for l in sys.stdin:
    j=json.loads(l[l.index('{'):])
    print(l[:16], '%3.0fs'%(j.get('total_duration_ms',0)/1000), j.get('trigger_source'), j.get('tokens_before'),'->',j.get('tokens_after'))" | tail
```

第二步（還沒做，先觀察第一步一兩天）：定時整合＋重啟 session。

- 重啟：官方目錄 plugin `hermes-session-reset-policy`（讀頂層 `session_reset:`，mode `idle`／`daily`／`both`），過了界線後的第一則訊息開新 session。它只重置、不寫任何東西
- 整合：重置前要有夜間排程把當天對話整理進筆記。**只寫獨立的每日流水帳，不直接改課表、接送表這些正本** —— 之前整合曾把未確認的內容寫進固定課表
- 代價：重置後不記得「昨天聊到一半的事」，只能靠筆記接；私訊和群組是分開的 session，都會被重置

## 3. 開洞（只有要對話才做）

```bash
cloudflared tunnel --url http://localhost:8646   # 正式用建議改 named tunnel，網址才固定
ngrok http 8646                                  # 開發用
```

**目前做法（2026-10-28）**：沒有網域，用 `skills/line-tunnel/` 常駐（launchd `com.joechiboo.juju.line-tunnel`）顧臨時 tunnel，斷了自動重開並用 LINE API 改 webhook URL，不用進 Console。細節見該 skill 的 `SKILL.md`。

手動做法：Tunnel 要一直開著。拿到 `https://` 網址後：
Developers Console → Messaging API → Webhook URL 填 `https://<tunnel>/line/webhook` → Verify 應得 200 → 開啟 Use webhook。

## 4. 啟動與驗證

```bash
hermes gateway
```

log 應出現 `LINE: webhook listening on ... :8646/line/webhook`。

驗證順序：

1. `curl -i https://<tunnel>/line/webhook/health` → `{"status":"ok","platform":"line"}`
2. Console 按 Verify → 200
3. 從 LINE 私訊小鳥一句 → 它要回
4. **反向測試**：請家人從自己的 LINE 加小鳥、傳一句 → 預期不回，`~/.hermes/logs/gateway.log` 出現 rejecting + 對方的 `U` ID
5. **群組**：把小鳥拉進家庭群、任何人說一句 → log 出現 rejecting + `C` ID → 填進 `LINE_ALLOWED_GROUPS` → 重啟 gateway → 再說一句，小鳥要回

五步都如預期，存取控制就確定了。

## 5. 排程推播（B 路線，不開洞也能用）

- `LINE_HOME_CHANNEL` 填自己的 `U` ID
- cron job 設 `deliver: line`，就會推到 `LINE_HOME_CHANNEL`
- 走獨立的 push-only sender，cron 與 gateway 分開 process 也能送
- 文件沒說 cron 怎麼指定群組；目前只示範 `U` ID。要往家庭群推的任務，先實測能否覆寫目的地，不行就暫時由個人收

Push 訊息是計量的（免費方案每月 200 則），reply 不計。

## 6. 疑難排解

| 症狀 | 原因／處理 |
|---|---|
| Verify 回「invalid signature」 | secret 抄錯，或 tunnel 改了 request body；先打 health endpoint |
| 群裡不回 | `LINE_ALLOWED_GROUPS` 沒有該 `C` ID，去 log 找 rejecting |
| 傳圖失敗「LINE_PUBLIC_URL must be set」 | LINE 只收 HTTPS 網址不收檔案，設 `LINE_PUBLIC_URL` |
| 「already in use by another profile」 | 另一個 Hermes profile 用同一組 token，停掉它或另開 channel |
| 小鳥不回、但 `hermes gateway status` 正常 | 斷的多半是 tunnel 不是 gateway。**先看 `logs/line-tunnel.log` 最後幾行非 cloudflared 的訊息**，最後一行是「上線」才算通；是「tunnel 沒起來」就是還在重試 |
| log 出現 `lookup api.trycloudflare.com: no such host` | Mac 睡著或剛醒、網路還沒接回。`pmset -g log \| grep -E ' (Sleep\|Wake) '` 對時間；醒著之後腳本會自己重試 |
| log 出現 `quick tunnel provisioning failed with status 429` | 被 trycloudflare 限流。**等就好，不要 kickstart**（重啟只會多打一次、退避歸零重來）。2026-12-15 實測退避 10→20→40→80 秒，醒來後約 6 分鐘接上 |

## 7. 限制

- 單則上限 5000 字，長回覆自動切 ~4500 字一則，一次最多 5 則
- 訊息不能編輯，串流回覆會以新訊息陸續送出
- 不渲染 Markdown，連結變成 `label (url)`
- 「輸入中」指示只在 1:1 有效
