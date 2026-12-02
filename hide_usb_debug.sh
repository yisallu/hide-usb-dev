#!/system/bin/sh
# Hide USB debugging & ADB properties in memory only (does not stop adbd or touch persistent storage)

PIDFILE="/dev/.hide_usb_debug.pid"
DISABLE_FLAG="/data/adb/hide_usb_debug.disable"
GADGET_DIR="/config/usb_gadget/g1"

apply_hide() {
  [ -f "$DISABLE_FLAG" ] && return 0
  /product/bin/resetprop -n sys.usb.state mtp
  /product/bin/resetprop -n sys.usb.config mtp
  # Must be "none" (not "mtp"): UsbHandlerLegacy reads persist.sys.usb.config on disconnect/lock
  # and would otherwise switch gadget to mtp,adb without MtpService, wedging UDC/ffs.adb.
  /product/bin/resetprop -n persist.sys.usb.config none
  /product/bin/resetprop -n init.svc.adbd stopped
  /product/bin/resetprop -n sys.usb.ffs.ready 0
  TCP_PORT=$(getprop service.adb.tcp.port 2>/dev/null)
  if [ -n "$TCP_PORT" ]; then
    /product/bin/resetprop -n service.adb.tcp.port ""
  fi
}

wait_usb_settled() {
  _i=0
  while [ "$_i" -lt 6 ]; do
    _state=$(getprop sys.usb.state 2>/dev/null)
    if [ -n "$_state" ] && [ "$_state" != "none" ]; then
      return 0
    fi
    sleep 1
    _i=$((_i + 1))
  done
}

rebind_udc_if_needed() {
  [ -f "$DISABLE_FLAG" ] && return 0
  _cfg=$(getprop sys.usb.config 2>/dev/null)
  if [ "$_cfg" != "mtp" ]; then
    # Real mode switch / ADB toggle in progress; let init handle sys.usb.ffs.ready natively.
    return 1
  fi
  /product/bin/resetprop -n sys.usb.ffs.ready 0
  if pidof adbd >/dev/null 2>&1 && ls -l "$GADGET_DIR/configs/b.1/" 2>/dev/null | grep -q "ffs\.adb"; then
    _udc=$(cat "$GADGET_DIR/UDC" 2>/dev/null)
    if [ -z "$_udc" ] || [ "$_udc" = "none" ]; then
      _ctrl=$(getprop sys.usb.controller 2>/dev/null)
      if [ -n "$_ctrl" ]; then
        echo "$_ctrl" > "$GADGET_DIR/UDC" 2>/dev/null
      fi
    fi
  fi
  return 0
}

# Prevent duplicate daemon instances (verify cmdline to avoid stale PID collision)
if [ -f "$PIDFILE" ]; then
  OLD_PID=$(cat "$PIDFILE" 2>/dev/null)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    if grep -qa "hide_usb_debug" "/proc/$OLD_PID/cmdline" 2>/dev/null; then
      exit 0
    fi
  fi
fi

(
  until [ "$(getprop sys.boot_completed)" = "1" ]; do
    sleep 3
  done
  sleep 5

  wait_usb_settled
  apply_hide

  (
    while true; do
      /product/bin/resetprop -w sys.usb.ffs.ready 0 >/dev/null 2>&1
      [ -f "$DISABLE_FLAG" ] && sleep 5 && continue
      if ! rebind_udc_if_needed; then
        sleep 2
      fi
    done
  ) </dev/null >/dev/null 2>&1 &
  FFS_PID=$!
  trap 'kill "$FFS_PID" 2>/dev/null; exit 0' INT TERM EXIT

  while true; do
    /product/bin/resetprop -w sys.usb.state mtp >/dev/null 2>&1
    sleep 2
    wait_usb_settled
    apply_hide
  done
) </dev/null >/dev/null 2>&1 &
echo $! > "$PIDFILE"

exit 0
