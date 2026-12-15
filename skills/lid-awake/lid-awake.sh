#!/bin/sh
# lid-awake：插電時闔蓋不睡，拔電就恢復正常睡眠。以 root 常駐（LaunchDaemon）。
# DRY_RUN=1 只印出會做什麼，不改設定（不需要 root）。
PATH=/usr/bin:/bin:/usr/sbin:/sbin
TICK=10

say() { echo "$(date '+%F %T') $*"; }
on_ac() { pmset -g ps | head -n 1 | grep -q "AC Power"; }
disabled() { pmset -g | grep -q "SleepDisabled[[:space:]]*1"; }
lid_closed() { ioreg -r -k AppleClamshellState -d 1 | grep -q '"AppleClamshellState" = Yes'; }
run() { if [ -n "$DRY_RUN" ]; then say "（dry-run）$*"; else "$@"; fi; }

# 被停掉時一定要還原，不然會留下「用電池闔蓋也不睡」
restore() { say "結束，還原 disablesleep 0"; run pmset -a disablesleep 0; exit 0; }
trap restore TERM INT

say "啟動"
while :; do
  if on_ac; then
    if ! disabled; then say "插電：闔蓋不睡"; run pmset -a disablesleep 1; fi
  elif disabled; then
    say "拔電：恢復正常睡眠"
    run pmset -a disablesleep 0
    # 蓋子已經闔著時，系統不會自己補睡，要主動叫它睡
    if lid_closed; then say "蓋子闔著，立刻睡"; run pmset sleepnow; fi
  fi
  [ -n "$DRY_RUN" ] && exit 0
  sleep $TICK &
  wait $!
done
