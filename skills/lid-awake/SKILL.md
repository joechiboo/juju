# lid-awake — 插電時闔蓋不睡

小鳥跑在這台 Mac 上，Mac 一睡小鳥就斷線。`pmset sleep 0` 和 `caffeinate` 只擋得住「放著自己睡著」，擋不住闔蓋（`IOPMLib.h` 明寫防睡眠 assertion 不管闔蓋）。這支讓「插著電」時闔蓋也醒著，拔電就恢復正常，免得蓋著放進包包還在燒電。

## 觸發

- 常駐：LaunchDaemon `com.joechiboo.juju.lid-awake`（root，因為要改 `pmset`），開機就跑
- 安裝／更新：`sudo sh skills/lid-awake/install.sh`
- 移除：`sudo sh skills/lid-awake/install.sh --uninstall`
- 看狀態：`tail /var/log/juju-lid-awake.log`、`pmset -g | grep SleepDisabled`
- 試跑（不改設定、不用 root）：`DRY_RUN=1 sh skills/lid-awake/lid-awake.sh`

## 需要

- `pmset`、`ioreg`（macOS 內建）
- 不用 `.env`、不推 LINE、不呼叫任何 API

## 規則

- 每 10 秒看一次電源：插電 → `pmset -a disablesleep 1`；用電池 → 還原成 `0`
- 拔電當下蓋子已經闔著：還原後主動 `pmset sleepnow`（系統不會自己補睡）
- 被停掉（bootout、關機）時還原成 `0`
- `disablesleep` 是全系統設定，沒有「只在插電時生效」的寫法，所以才需要這支在旁邊切

## 限制

- root 跑的是 `/usr/local/libexec/juju-lid-awake.sh` 這份複本，不是 repo 裡的檔案（repo 小鳥改得動，不能讓 root 直接執行）。**改了 `lid-awake.sh` 要重跑一次安裝才生效**
- 拔電到睡著最多慢 10 秒
- 闔蓋睡著後再插電會不會自己醒來接手，沒驗證；保險做法是先插電再闔蓋
- 闔蓋醒著時螢幕是關的，但機身會比睡眠時熱，放桌上用，不要悶在包裡
- 腳本被 `kill -9` 來不及還原時，`KeepAlive` 會在幾秒內重開並依當下電源修正
