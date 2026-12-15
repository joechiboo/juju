#!/bin/sh
# 安裝／更新 lid-awake。用法：sudo sh skills/lid-awake/install.sh　（移除：加 --uninstall）
# 腳本複製到 root 才能寫的位置：root 常駐程式不能直接跑使用者（或小鳥）改得動的檔案。
set -e
[ "$(id -u)" = 0 ] || { echo "要用 sudo 跑"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=com.joechiboo.juju.lid-awake
PLIST=/Library/LaunchDaemons/$LABEL.plist
BIN=/usr/local/libexec/juju-lid-awake.sh

launchctl bootout system/$LABEL 2>/dev/null || true
if [ "$1" = "--uninstall" ]; then
  rm -f "$PLIST" "$BIN"
  pmset -a disablesleep 0
  echo "已移除，disablesleep 還原為 0"
  exit 0
fi
mkdir -p /usr/local/libexec
install -o root -g wheel -m 755 "$HERE/lid-awake.sh" "$BIN"
install -o root -g wheel -m 644 "$HERE/../../config/launchd/$LABEL.plist" "$PLIST"
launchctl bootstrap system "$PLIST"
sleep 2
echo "已安裝。log：/var/log/juju-lid-awake.log"
tail -n 3 /var/log/juju-lid-awake.log 2>/dev/null || true
