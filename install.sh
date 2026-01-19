#!/bin/bash
# Arch Linux Update Checker 安装脚本

set -e

echo "=== Arch Linux Update Checker 安装脚本 ==="

# 检查依赖
echo "检查依赖..."

if ! command -v checkupdates &> /dev/null; then
    echo "❌ checkupdates 未找到"
    echo "   请运行: sudo pacman -S pacman-contrib"
    exit 1
fi
echo "✓ checkupdates (pacman-contrib)"

if ! command -v notify-send &> /dev/null; then
    echo "❌ notify-send 未找到"
    echo "   请运行: sudo pacman -S libnotify"
    exit 1
fi
echo "✓ notify-send (libnotify)"

if command -v yay &> /dev/null; then
    echo "✓ yay (可选，用于 AUR 检查)"
else
    echo "⚠ yay 未找到，将跳过 AUR 更新检查"
fi

# 创建目录
echo ""
echo "创建目录..."
mkdir -p ~/.local/bin
mkdir -p ~/.config/systemd/user
mkdir -p ~/.local/state/arch-update-checker

# 获取脚本所在目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# 复制文件
echo "安装文件..."
cp "$SCRIPT_DIR/arch-update-checker.py" ~/.local/bin/
chmod +x ~/.local/bin/arch-update-checker.py
echo "  ✓ ~/.local/bin/arch-update-checker.py"

cp "$SCRIPT_DIR/arch-update-checker.service" ~/.config/systemd/user/
echo "  ✓ ~/.config/systemd/user/arch-update-checker.service"

cp "$SCRIPT_DIR/arch-update-checker.timer" ~/.config/systemd/user/
echo "  ✓ ~/.config/systemd/user/arch-update-checker.timer"

# 重新加载 systemd
echo ""
echo "配置 systemd..."
systemctl --user daemon-reload

# 启用并启动 timer
systemctl --user enable arch-update-checker.timer
systemctl --user start arch-update-checker.timer

echo ""
echo "=== 安装完成！ ==="
echo ""
echo "常用命令："
echo "  查看 timer 状态:   systemctl --user status arch-update-checker.timer"
echo "  手动运行一次:      systemctl --user start arch-update-checker.service"
echo "  查看日志:          journalctl --user -u arch-update-checker.service"
echo "  停用定时器:        systemctl --user disable --now arch-update-checker.timer"
echo ""
echo "状态文件保存在: ~/.local/state/arch-update-checker/"