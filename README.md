# Linux Desktop Widgets (桌面小组件中心)

基于 PyQt6 构建的 Linux 液态玻璃（Liquid Glass）桌面小组件套件与可视化管理中心，支持 X11 / GNOME 桌面层级放置、磁吸对齐防重叠、实时主题切换与共享玻璃透明度控制。

## 功能特性

- **AI 额度与电量 (`quota`)**：本地只读汇总本机电量、Antigravity（Claude/GPT 与 Gemini 5h/周额度）、Codex 本地会话额度、CPU 与内存占用，支持 8 格自由拖拽排布与单/双行切换。
- **时钟与月历 (`clock`)**：提供标准月历卡片与紧凑胶囊卡片两种样式，支持显示秒数与周末高亮。
- **系统性能监控 (`system`)**：实时读取 `/proc/stat`、`/proc/meminfo`、`/proc/net/dev`、`/sys/class/thermal` 与磁盘占用，显示 CPU 负载/温度、内存、根分区与上下行网速。
- **专注番茄钟 (`pomodoro`)**：桌面直接点击开始/暂停、重置与切换专注/休息，支持 15/25/45/60 分钟专注与 5/10/15 分钟休息配置。
- **桌面交互与窗口管理**：
  - 支持桌面层（`_NET_WM_WINDOW_TYPE_DESKTOP` 置于普通窗口下方并兼容 DING 桌面图标）或置顶（`above`）模式。
  - 拖拽自动边缘磁吸（16px 网格间距）与多小组件防重叠推开。
  - 右键玻璃菜单支持快速刷新、锁定位置、打开管理中心或隐藏卡片。
  - 支持搭配可选的 GNOME Shell 46 扩展开启 Mutter 合成器实时毛玻璃背景模糊。

## 界面预览

| 管理中心（深色） | 管理中心（浅色） |
| :---: | :---: |
| ![Studio Dark](assets/screenshots/studio-dark.png) | ![Studio Light](assets/screenshots/studio-light.png) |

| AI 额度与电量 | 时钟与月历 |
| :---: | :---: |
| ![Quota Widget](assets/screenshots/widget-quota-dark.png) | ![Clock Widget](assets/screenshots/widget-clock-dark.png) |

| 系统性能监控 | 专注番茄钟 |
| :---: | :---: |
| ![System Widget](assets/screenshots/widget-system-dark.png) | ![Pomodoro Widget](assets/screenshots/widget-pomodoro-dark.png) |

## 安装

### 方式一：从 GitHub Releases 安装（推荐）

从 [GitHub Releases](https://github.com/Galore9795/linux-desktop-widgets/releases) 下载 `linux-desktop-widgets-v0.1.1-linux.tar.gz` 与对应的 `.sha256` 校验文件：

```bash
sha256sum -c linux-desktop-widgets-v0.1.1-linux.tar.gz.sha256
tar -xzf linux-desktop-widgets-v0.1.1-linux.tar.gz
cd linux-desktop-widgets-v0.1.1
bash install.sh
```

> 说明：`install.sh` 会在检测到 `apt-get` 时安装 `python3-pyqt6`、`python3-pyqt6.qtsvg`、`qt6-image-formats-plugins`、`libxcb-cursor0`、`x11-utils` 和 `fonts-noto-cjk`，随后将应用按版本安装到 `~/.local/share/linux-desktop-widgets`，并生成 `~/.local/bin/linux-desktop-widgets`、桌面菜单入口和 systemd 用户服务。非 Debian/Ubuntu 系统请手动安装上述依赖后执行 `bash install.sh --skip-deps`。

### 方式二：从源码安装

```bash
git clone https://github.com/Galore9795/linux-desktop-widgets.git
cd linux-desktop-widgets
bash install.sh
```

### 卸载

```bash
bash install.sh --uninstall
```

卸载会停用并移除启动器、桌面快捷方式、systemd 用户服务和版本化安装目录，同时保留 `~/.config/linux-desktop-widgets` 与 `~/.local/state/linux-desktop-widgets` 中的个人配置。

## 使用说明

```bash
# 打开桌面小组件管理中心
~/.local/bin/linux-desktop-widgets --manager

# 启动桌面小组件守护窗口（渲染所有已启用组件）
~/.local/bin/linux-desktop-widgets --runner

# 示例数据 / 指定主题 / 离屏截图
~/.local/bin/linux-desktop-widgets --manager --demo --theme dark
~/.local/bin/linux-desktop-widgets --runner --widget quota --demo --screenshot preview.png

# 启用并立即启动 systemd 用户开机自启
systemctl --user enable --now linux-desktop-widgets.service
```

## 可选：GNOME 实时毛玻璃扩展

如果使用 GNOME Shell 46（X11/Wayland）并希望小组件与右键菜单获得底层动态背景模糊，可安装仓库自带的可选扩展（详情见 [gnome-extension/glass-backdrop/README.md](gnome-extension/glass-backdrop/README.md)）：

```bash
TARGET="$HOME/.local/share/gnome-shell/extensions/crosspet-glass-backdrop@linreburn.local"
mkdir -p "$TARGET"
cp -r gnome-extension/glass-backdrop/* "$TARGET/"
gnome-extensions enable crosspet-glass-backdrop@linreburn.local
```

未安装该扩展时，小组件会自动使用内置半透明液态玻璃渲染，不影响正常使用。

## 本地数据源与隐私说明

所有读取均为 **100% 本机只读**，不会向任何外部服务器上传或遥测数据：

- **电池与系统指标**：读取 `/sys/class/power_supply`、`/sys/class/thermal`、`/proc/stat`、`/proc/meminfo`、`/proc/net/dev` 与根分区磁盘统计。
- **AI 额度**：仅在本机存在对应进程或会话日志时读取：
  - Codex：只读解析 `$CODEX_HOME/sessions`（默认 `~/.codex/sessions`）中的 `rate_limits` 记录（可用 `DESKTOP_WIDGETS_CODEX_SESSIONS` 覆盖）。
  - Antigravity：通过本机 `~/.gemini/antigravity/daemon/hub_*.json` 回环端口查询用户配额摘要。
- **配置与缓存位置**：`$XDG_CONFIG_HOME/linux-desktop-widgets/` 与 `$XDG_STATE_HOME/linux-desktop-widgets/`。

## 开发、测试与打包

```bash
# 运行完整单元测试（离屏模式）
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -t . -v

# 生成 MANIFEST.json 校验清单并打包发布归档
python3 build_release.py
```

## 开源协议

基于 [MIT License](LICENSE) 开源。
