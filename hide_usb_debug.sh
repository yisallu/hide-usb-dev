#!/system/bin/sh
# Hide USB debugging & ADB properties in memory only (does not stop adbd or touch persistent storage)

PIDFILE="/data/local/tmp/hide_usb_debug.pid"
DISABLE_FLAG="/data/adb/hide_usb_debug.disable"

apply_hide() {
  [ -f "$DISABLE_FLAG" ] && return 0
  /product/bin/resetprop -n sys.usb.state mtp
  /product/bin/resetprop -n sys.usb.config mtp
  /product/bin/resetprop -n persist.sys.usb.config mtp
  /product/bin/resetprop -n init.svc.adbd stopped
}

# Prevent duplicate daemon instances
if [ -f "$PIDFILE" ]; then
  OLD_PID=$(cat "$PIDFILE" 2>/dev/null)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    exit 0
  fi
fi

(
  until [ "$(getprop sys.boot_completed)" = "1" ]; do
    sleep 3
  done
  sleep 5

  echo $$ > "$PIDFILE"
  apply_hide

  while true; do
    /product/bin/resetprop -w sys.usb.state mtp >/dev/null 2>&1
    sleep 2
    apply_hide
  done
) >/dev/null 2>&1 &

exit 0
