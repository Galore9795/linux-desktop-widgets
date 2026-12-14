#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --skip-deps && $1 != --uninstall ) ]]; then
  echo 'Usage: bash install.sh [--skip-deps | --uninstall]' >&2
  exit 2
fi

if [[ $(id -u) == 0 ]]; then
  echo '请使用当前桌面用户运行 bash install.sh，不要使用 sudo。' >&2
  exit 2
fi

if [[ ${1:-} == --uninstall ]]; then
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now linux-desktop-widgets.service >/dev/null 2>&1 || true
  fi
  /usr/bin/python3 installer.py uninstall
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload >/dev/null 2>&1 || true
  fi
  exit 0
fi

if [[ ${1:-} != --skip-deps ]]; then
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y \
      python3 \
      python3-pyqt6 \
      python3-pyqt6.qtsvg \
      qt6-image-formats-plugins \
      libxcb-cursor0 \
      x11-utils \
      fonts-noto-cjk
  else
    echo '未检测到 apt-get。请手动安装以下依赖后使用 bash install.sh --skip-deps：' >&2
    echo '  python3, PyQt6 (QtCore/QtGui/QtWidgets/QtSvg/QtNetwork/QtDBus), libxcb-cursor0, xprop, Noto Sans CJK SC' >&2
    exit 2
  fi
fi

/usr/bin/python3 installer.py install
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

echo
echo '安装完成！常用命令：'
echo '  打开小组件管理中心：~/.local/bin/linux-desktop-widgets --manager'
echo '  启动桌面小组件进程：~/.local/bin/linux-desktop-widgets --runner'
echo '  启用并立即自启服务：systemctl --user enable --now linux-desktop-widgets.service'
