import argparse
import os
import shutil
import sqlite3
import subprocess

PKG = "com.pocof5.hideusbdev"
SCOPES = ["system", "android", "com.android.providers.settings"]
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
TMP_DIR = os.path.join(ROOT_DIR, "tmp_db")


def get_adb_prefix(serial: str | None) -> str:
    return f"adb -s {serial}" if serial else "adb"


def run(cmd, check=True):
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed: {cmd}\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
    return res


def main():
    parser = argparse.ArgumentParser(description="Enable HideUsbDev in LSPosed modules_config.db")
    parser.add_argument("--serial", default=os.environ.get("ADB_SERIAL", "").strip(), help="Optional ADB device serial")
    args = parser.parse_args()
    adb = get_adb_prefix(args.serial or None)

    res = run(f'{adb} shell "pm path {PKG}"')
    apk_path = ""
    for line in res.stdout.splitlines():
        if line.startswith("package:"):
            apk_path = line.replace("package:", "", 1).strip()
            break
    if not apk_path:
        raise RuntimeError(f"{PKG} is not installed")
    print("APK Path:", apk_path)

    if os.path.exists(TMP_DIR):
        shutil.rmtree(TMP_DIR)
    os.makedirs(TMP_DIR, exist_ok=True)

    # 1. Backup on device & copy db + wal + shm to tmp for pull
    run(f'''{adb} shell "su -c 'mkdir -p /data/local/tmp/lspd_pull && cp -f /data/adb/lspd/config/modules_config.db /data/local/tmp/modules_config.db.bak && cp -f /data/adb/lspd/config/modules_config.db* /data/local/tmp/lspd_pull/ && chmod 666 /data/local/tmp/lspd_pull/*'"''')

    for ext in ("", "-wal", "-shm"):
        fname = f"modules_config.db{ext}"
        r = run(f'{adb} pull /data/local/tmp/lspd_pull/{fname} "{os.path.join(TMP_DIR, fname)}"', check=False)
        if ext == "" and r.returncode != 0:
            raise RuntimeError(f"Failed to pull {fname}: {r.stderr}")

    db_file = os.path.join(TMP_DIR, "modules_config.db")
    conn = sqlite3.connect(db_file)
    c = conn.cursor()

    existing_modules = c.execute("SELECT m.module_pkg_name, COALESCE(s.enabled, -1) FROM modules m LEFT JOIN modules_state s ON m.module_pkg_name=s.module_pkg_name ORDER BY m.module_pkg_name").fetchall()
    print("Existing modules before edit:", existing_modules)
    rider_scopes_before = c.execute("SELECT app_pkg_name, user_id FROM scope WHERE module_pkg_name='com.rider.meituanmonitor' ORDER BY app_pkg_name").fetchall()
    print("MeituanMonitor scopes before:", rider_scopes_before)

    c.execute("INSERT OR REPLACE INTO modules (module_pkg_name, apk_path) VALUES (?, ?)", (PKG, apk_path))
    c.execute("INSERT OR REPLACE INTO modules_state (module_pkg_name, user_id, enabled, scope_request_blocked) VALUES (?, 0, 1, 0)", (PKG,))
    for app_pkg in SCOPES:
        c.execute("INSERT OR REPLACE INTO scope (module_pkg_name, app_pkg_name, user_id) VALUES (?, ?, 0)", (PKG, app_pkg))
    conn.commit()

    # Merge WAL cleanly into single main db file
    c.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    conn.commit()

    modules_after = c.execute("SELECT m.module_pkg_name, COALESCE(s.enabled, -1) FROM modules m LEFT JOIN modules_state s ON m.module_pkg_name=s.module_pkg_name ORDER BY m.module_pkg_name").fetchall()
    rider_scopes_after = c.execute("SELECT app_pkg_name, user_id FROM scope WHERE module_pkg_name='com.rider.meituanmonitor' ORDER BY app_pkg_name").fetchall()
    hide_scopes = c.execute("SELECT app_pkg_name, user_id FROM scope WHERE module_pkg_name=? ORDER BY app_pkg_name", (PKG,)).fetchall()
    conn.close()

    assert rider_scopes_before == rider_scopes_after, "MeituanMonitor scopes changed unexpectedly!"
    assert set(x[0] for x in existing_modules).issubset(set(x[0] for x in modules_after)), "Existing modules lost!"

    print("Modules after edit:", modules_after)
    print("HideUsbDev scopes:", hide_scopes)

    # 2. Push merged DB back and remove stale wal/shm
    run(f'{adb} push "{db_file}" /data/local/tmp/modules_config.db.new')
    run(f'''{adb} shell "su -c 'cp -f /data/local/tmp/modules_config.db.new /data/adb/lspd/config/modules_config.db && rm -f /data/adb/lspd/config/modules_config.db-wal /data/adb/lspd/config/modules_config.db-shm /data/local/tmp/modules_config.db.new && rm -rf /data/local/tmp/lspd_pull && chown root:root /data/adb/lspd/config/modules_config.db && chmod 666 /data/adb/lspd/config/modules_config.db'"''')
    shutil.rmtree(TMP_DIR, ignore_errors=True)
    print("LSPosed modules_config.db updated successfully!")


if __name__ == "__main__":
    main()
