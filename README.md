# HideUsbDev — 不断开 USB ADB 的开发者选项与 USB 调试双层零注入隐藏方案

本项目用于在 **Android 15（HyperOS / Magisk + Zygisk Next + LSPosed）** 环境下解决一个典型刚需问题：  
**需要长期通过 USB 数据线让电脑端 AI / ADB 辅助操控手机，但又不想被各类风控 App 检测到“开发者选项已开启 / USB 调试已连接”。**

与常见的“打开目标 App 时真关掉 USB 调试”（会直接断开电脑控制）或“把 Hook 模块注入到每一个第三方 App”（容易触发 Xposed 注入检测）不同，本方案采用**双层零注入架构**：全程保持电脑 USB ADB 不断连、不对任何第三方目标 App 注入代码。

---

## 一、 双层工作原理

### 1. 底层系统属性隐藏层（`hide_usb_debug.sh`）
部署在 Magisk `/data/adb/service.d/hide_usb_debug.sh`，开机自动在后台运行：
- 利用 `/product/bin/resetprop -n` **仅修改内存属性区**（不加 `-p`，绝不写入持久化存储）：
  - `sys.usb.state` → `mtp`
  - `sys.usb.config` → `mtp`
  - `persist.sys.usb.config` → `none`（关闭 USB 调试时的系统原生默认值；避免 `UsbHandlerLegacy` 在拔线/锁屏时读到 `mtp` 误切 `mtp,adb` 导致 `ffs.mtp` 卡死 UDC）
  - `init.svc.adbd` → `stopped`
  - `sys.usb.ffs.ready` → `0`
- **为什么不断线且重启后 ADB 仍在？**  
  `resetprop -n` 绕过 `property_service` 直接覆写属性内存区，既不会通知 `init` 重启或停止 `adbd` 守护进程，也不会改动持久化存储中的 `persist.sys.usb.config=adb`。
- **自动 UDC 重绑定（解决拔线后重插无法识别）**：  
  因为内存中的 `sys.usb.config` 被伪装为 `mtp`，拔线导致内核解绑 FunctionFS 后，`adbd` 重开 `ep0` 并把 `sys.usb.ffs.ready` 设为 `1` 时 `init` 不会触发重绑 `UDC`。脚本通过零轮询子协程 `/product/bin/resetprop -w sys.usb.ffs.ready 0` 在毫秒级唤醒，在隐藏态下复位标记并自动将 `sys.usb.controller` 写回 `/config/usb_gadget/g1/UDC`，保证免重开关 USB 调试即插即连。
- **插拔自动续隐**：  
  主循环通过 `/product/bin/resetprop -w sys.usb.state mtp` 事件阻塞等待（零 CPU 轮询占用）。一旦模式切换导致系统把 `sys.usb.state` 改回 `adb`，待状态稳定后即自动重新覆写隐藏。

### 2. 系统服务端隐藏层（`HideUsbDev` LSPosed 模块）
极简 LSPosed 模块（包名 `com.pocof5.hideusbdev`），**仅勾选系统自身作用域**：
- `system`
- `android`
- `com.android.providers.settings`

完全**不勾选、不注入任何第三方目标 App**。其核心文件 `HideUsbDevHook.java` 在 `system_server` 进程中 Hook `com.android.providers.settings.SettingsProvider` 的 `call`（`GET_global` / `GET_secure` / `GET_system`）与 `query` 接口：
- **拦截键值**：`adb_enabled`、`development_settings_enabled`、`adb_wifi_enabled`。
- **对普通第三方应用**：统一将返回值中的 `"value"` 替换为 `"0"`（显示为未开启）。
- **严格放行白名单**：
  - 所有系统核心 UID（`appId < 10000`，含 `root` / `system` / `shell(adb)`）；
  - 所有系统应用与系统更新应用（`FLAG_SYSTEM` / `FLAG_UPDATED_SYSTEM_APP`）；
  - 系统设置、安全中心、Shizuku、Magisk、LSPosed、HMA-OSS 及个人辅助工具等（见 `EXEMPT_PACKAGES`）。

---

## 二、 目录结构

```text
hide-usb-dev/
├── README.md
├── hide_usb_debug.sh          # Magisk service.d 底层属性隐藏与插拔监听脚本
├── build.py                   # 使用 aapt2 + javac + d8 + uber-apk-signer 打包签名
├── enable_lsposed.py          # 安全合并 WAL 并在 LSPosed modules_config.db 中启用模块
├── HideUsbDev.apk             # 已编译签名的安装包
└── src/main/
    ├── AndroidManifest.xml
    ├── assets/xposed_init
    ├── res/values/arrays.xml
    └── java/com/pocof5/hideusbdev/HideUsbDevHook.java
```

---

## 三、 部署与安装步骤

### 1. 部署底层属性隐藏脚本
```bash
adb push hide_usb_debug.sh /data/local/tmp/hide_usb_debug.sh
adb shell "su -c '
  cp /data/local/tmp/hide_usb_debug.sh /data/adb/service.d/hide_usb_debug.sh &&
  rm -f /data/local/tmp/hide_usb_debug.sh &&
  chown root:root /data/adb/service.d/hide_usb_debug.sh &&
  chmod 755 /data/adb/service.d/hide_usb_debug.sh &&
  nohup sh /data/adb/service.d/hide_usb_debug.sh </dev/null >/dev/null 2>&1 &
'"
```

### 2. 安装并启用 `HideUsbDev` 系统层模块
1. 安装 APK（如需自行修改白名单后重编译，可运行 `python build.py`）：
   ```bash
   adb install -r HideUsbDev.apk
   ```
2. 在 **LSPosed 管理器 → 模块** 中启用 **HideUsbDev**，确认仅勾选 `系统框架 (system)` / `android` / `设置存储 (com.android.providers.settings)`；或直接执行自动配置脚本（安全合并 WAL 数据库）：
   ```bash
   python enable_lsposed.py
   ```
3. **重启一次手机**，让 `SettingsProvider` Hook 生效。

---

## 四、 验证方式

重启后可通过 ADB 检查（`adb` 仍保持连通）：

```bash
# 1. 底层属性已显示为 mtp / none / stopped，但 adb_enabled 在 shell 视角仍为 1
adb shell "getprop sys.usb.state; getprop sys.usb.config; getprop persist.sys.usb.config; getprop init.svc.adbd"
adb shell "settings get global adb_enabled"

# 2. 持久化属性仍保留 adb（确保重启后自动启动 adbd）
adb shell "su -c '/product/bin/resetprop -P persist.sys.usb.config'"

# 3. 确认 LSPosed 已成功 Hook SettingsProvider
adb shell "su -c 'grep HideUsbDev /data/adb/lspd/log/modules_*.log | tail -n 5'"
# 期望输出包含: [HideUsbDev] SettingsProvider hooked successfully
```

---

## 五、 停用与回退

- **临时停用底层属性隐藏**：在手机创建空标记文件 `/data/adb/hide_usb_debug.disable`（或删除 `/data/adb/service.d/hide_usb_debug.sh`）并重启即可。
- **停用系统层拦截**：在 LSPosed 管理器中关闭 `HideUsbDev` 开关后重启，或直接卸载 `com.pocof5.hideusbdev`。
