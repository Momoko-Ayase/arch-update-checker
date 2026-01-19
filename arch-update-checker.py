#!/usr/bin/env python3
"""
Arch Linux Update Checker
检查 Arch Linux 官方仓库和 AUR 的更新，并发送桌面通知。
"""

import subprocess
import hashlib
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.request import urlopen, Request
from urllib.error import URLError

# 配置
CONFIG_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "arch-update-checker"
NOTIFIED_FILE = CONFIG_DIR / "notified_updates.json"
LOG_FILE = CONFIG_DIR / "last_run.log"
RSS_URL = "https://archlinux.org/feeds/news/"
RSS_TIMEOUT = 30
# 只检查最近 N 天内的新闻
RSS_MAX_AGE_DAYS = 30


def log(msg:  str):
    """打印并记录日志"""
    print(msg)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(f"{msg}\n")
    except:
        pass


def ensure_config_dir():
    """确保配置目录存在"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_notified_updates() -> dict:
    """加载已通知的更新记录"""
    if NOTIFIED_FILE.exists():
        try:
            with open(NOTIFIED_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"hash": "", "packages": {}, "notified_rss": []}
    return {"hash": "", "packages": {}, "notified_rss": []}


def save_notified_updates(data: dict):
    """保存已通知的更新记录"""
    ensure_config_dir()
    with open(NOTIFIED_FILE, "w") as f:
        json.dump(data, f, indent=2)


def check_official_updates() -> list[tuple[str, str, str]]:
    """
    使用 checkupdates 检查官方仓库更新（不会影响本地 pacman 缓存）
    返回:  [(包名, 当前版本, 新版本), ...]
    """
    updates = []
    env = os.environ.copy()
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/bin:/usr/sbin:/sbin:/bin:" + env.get("PATH", "")
    if "TMPDIR" not in env:
        env["TMPDIR"] = "/tmp"

    try:
        log(f"  运行 checkupdates...")
        result = subprocess.run(
            ["checkupdates"],
            capture_output=True,
            text=True,
            timeout=120,
            env=env
        )
        log(f"  checkupdates 返回码: {result.returncode}")

        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                if line: 
                    match = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)$", line)
                    if match:
                        updates.append((match.group(1), match.group(2), match.group(3)))
        elif result.returncode == 1:
            log(f"  checkupdates 错误: {result.stderr}")

    except subprocess.TimeoutExpired:
        log("  checkupdates 超时")
    except FileNotFoundError:
        log("  错误: checkupdates 未找到，请安装 pacman-contrib")
    except Exception as e: 
        log(f"  checkupdates 异常: {e}")

    return updates


def check_aur_updates() -> list[tuple[str, str, str]]:
    """
    检查 AUR 更新
    返回: [(包名, 当前版本, 新版本), ...]
    """
    updates = []

    try:
        result = subprocess.run(
            ["pacman", "-Qm"],
            capture_output=True,
            text=True,
            timeout=30
        )
        if result.returncode != 0 or not result.stdout.strip():
            return updates

        foreign_packages = {}
        for line in result.stdout.strip().split("\n"):
            if line: 
                parts = line.split()
                if len(parts) >= 2:
                    foreign_packages[parts[0]] = parts[1]
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return updates

    if not foreign_packages:
        return updates

    with tempfile.TemporaryDirectory() as tmpdir:
        env = os.environ.copy()
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/bin:/usr/sbin:/sbin:/bin:" + env.get("PATH", "")
        env["XDG_CACHE_HOME"] = tmpdir

        try:
            log("  运行 yay -Qua...")
            result = subprocess.run(
                ["yay", "-Qua"],
                capture_output=True,
                text=True,
                timeout=180,
                env=env
            )
            log(f"  yay 返回码: {result.returncode}")

            if result.returncode == 0 and result.stdout.strip():
                for line in result.stdout.strip().split("\n"):
                    if line:
                        match = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)$", line)
                        if match:
                            updates.append((match.group(1), match.group(2), match.group(3)))
        except subprocess.TimeoutExpired:
            log("  yay AUR 检查超时")
        except FileNotFoundError:
            log("  yay 未找到，跳过 AUR 检查")
        except Exception as e:
            log(f"  yay 异常: {e}")

    return updates


def fetch_rss_news() -> list[dict]:
    """
    获取 Arch Linux 新闻 RSS
    返回: [{"title": str, "date": datetime, "link": str}, ...]
    按日期降序排列（最新的在前）
    """
    news = []
    try:
        req = Request(RSS_URL, headers={"User-Agent": "Arch-Update-Checker/1.0"})
        with urlopen(req, timeout=RSS_TIMEOUT) as response:
            content = response.read()
            root = ET.fromstring(content)

            for item in root.findall(".//item"):
                title_elem = item.find("title")
                pub_date_elem = item.find("pubDate")
                link_elem = item.find("link")

                if title_elem is not None and title_elem.text:
                    news_item = {
                        "title": title_elem.text.strip(),
                        "date":  None,
                        "link": link_elem.text.strip() if link_elem is not None and link_elem.text else ""
                    }

                    # 解析日期
                    if pub_date_elem is not None and pub_date_elem.text:
                        try:
                            news_item["date"] = parsedate_to_datetime(pub_date_elem.text.strip())
                        except (ValueError, TypeError):
                            pass

                    news.append(news_item)

        # 按日期降序排列（最新的在前）
        news.sort(key=lambda x: x["date"] if x["date"] else datetime.min.replace(tzinfo=None), reverse=True)

    except (URLError, ET.ParseError) as e:
        log(f"  获取 RSS 失败: {e}")

    return news


def check_packages_in_rss(
    packages: list[str],
    rss_news: list[dict],
    notified_rss: list[str]
) -> list[dict]:
    """
    检查更新包是否出现在最近的 RSS 新闻标题中
    返回: [{"pkg": str, "title": str, "date": datetime, "link": str}, ...]
    只返回最近 RSS_MAX_AGE_DAYS 天内的新闻，按日期降序排列
    """
    matches = []
    now = datetime.now().astimezone()
    cutoff_date = now - timedelta(days=RSS_MAX_AGE_DAYS)

    for news_item in rss_news:
        # 跳过太旧的新闻
        if news_item["date"]:
            if news_item["date"] < cutoff_date: 
                continue
        
        # 跳过已经通知过的新闻（通过标题识别）
        if news_item["title"] in notified_rss:
            continue

        title = news_item["title"]

        for pkg in packages:
            # 不区分大小写匹配包名
            if re.search(rf"\b{re.escape(pkg)}\b", title, re.IGNORECASE):
                matches.append({
                    "pkg": pkg,
                    "title": title,
                    "date": news_item["date"],
                    "link": news_item["link"]
                })
                break  # 每条新闻只匹配一次

    # 按日期降序排列（最新的在前）
    matches.sort(key=lambda x: x["date"] if x["date"] else datetime.min.replace(tzinfo=None), reverse=True)

    return matches


def send_notification(title: str, body: str, urgency: str = "normal"):
    """发送桌面通知"""
    try:
        env = os.environ.copy()
        if "DISPLAY" not in env:
            env["DISPLAY"] = ":0"
        if "DBUS_SESSION_BUS_ADDRESS" not in env:
            uid = os.getuid()
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix: path=/run/user/{uid}/bus"

        subprocess.run(
            ["notify-send", "-u", urgency, "-a", "Arch Update Checker", title, body],
            timeout=10,
            env=env
        )
        log(f"  通知已发送: {title}")
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        log(f"  发送通知失败: {e}")


def compute_updates_hash(updates: list[tuple[str, str, str]]) -> str:
    """计算更新列表的哈希值"""
    update_str = "|".join(f"{pkg}:{old}->{new}" for pkg, old, new in sorted(updates))
    return hashlib.sha256(update_str.encode()).hexdigest()


def get_new_updates(
    current_updates: list[tuple[str, str, str]],
    notified_data: dict
) -> list[tuple[str, str, str]]:
    """获取尚未通知过的新更新"""
    notified_packages = notified_data.get("packages", {})
    new_updates = []

    for pkg, old_ver, new_ver in current_updates:
        update_key = f"{old_ver}->{new_ver}"
        if notified_packages.get(pkg) != update_key:
            new_updates.append((pkg, old_ver, new_ver))

    return new_updates


def main():
    ensure_config_dir()

    try:
        LOG_FILE.write_text("")
    except:
        pass

    log(f"[{datetime.now().isoformat()}] 开始检查更新...")
    log(f"  UID: {os.getuid()}, HOME: {os.environ.get('HOME', 'unset')}")
    log(f"  DISPLAY: {os.environ.get('DISPLAY', 'unset')}")
    log(f"  DBUS:  {os.environ.get('DBUS_SESSION_BUS_ADDRESS', 'unset')[:50]}...")

    notified_data = load_notified_updates()
    notified_rss = notified_data.get("notified_rss", [])

    # 检查官方仓库更新
    log("检查官方仓库更新...")
    official_updates = check_official_updates()
    log(f"  找到 {len(official_updates)} 个官方仓库更新")

    # 检查 AUR 更新
    log("检查 AUR 更新...")
    aur_updates = check_aur_updates()
    log(f"  找到 {len(aur_updates)} 个 AUR 更新")

    # 合并所有更新
    all_updates = official_updates + aur_updates

    if not all_updates:
        log("没有可用更新")
        save_notified_updates({"hash": "", "packages": {}, "notified_rss": notified_rss})
        return

    # 获取新的更新（未通知过的）
    new_updates = get_new_updates(all_updates, notified_data)

    # 获取 RSS 新闻（无论是否有新更新都检查，因为可能有新的 RSS 新闻）
    log("获取 Arch Linux 新闻...")
    rss_news = fetch_rss_news()
    log(f"  获取到 {len(rss_news)} 条新闻")

    # 检查所有待更新的包是否出现在新闻中（使用所有更新，不只是新更新）
    all_pkg_names = [pkg for pkg, _, _ in all_updates]
    rss_matches = check_packages_in_rss(all_pkg_names, rss_news, notified_rss)
    log(f"  匹配到 {len(rss_matches)} 条相关新闻（{RSS_MAX_AGE_DAYS}天内，未通知过）")

    # 发送更新通知（如果有新更新）
    if new_updates:
        log(f"发现 {len(new_updates)} 个新更新需要通知")

        official_new = [(p, o, n) for p, o, n in new_updates if (p, o, n) in official_updates]
        aur_new = [(p, o, n) for p, o, n in new_updates if (p, o, n) in aur_updates]

        body_parts = []

        if official_new:
            body_parts.append(f"📦 官方仓库:  {len(official_new)} 个")
            pkg_names = [p for p, _, _ in official_new[: 5]]
            if len(official_new) > 5:
                pkg_names.append(f"...等共 {len(official_new)} 个")
            body_parts.append("  " + ", ".join(pkg_names))

        if aur_new: 
            body_parts.append(f"🔧 AUR: {len(aur_new)} 个")
            pkg_names = [p for p, _, _ in aur_new[:5]]
            if len(aur_new) > 5:
                pkg_names.append(f"...等共 {len(aur_new)} 个")
            body_parts.append("  " + ", ".join(pkg_names))

        send_notification(
            f"🔄 Arch Linux 有 {len(new_updates)} 个新更新",
            "\n".join(body_parts)
        )
    else:
        log("所有更新已通知过，无需重复提醒")

    # 发送 RSS 警告通知（如果有匹配的新闻）
    if rss_matches: 
        # 按日期分组显示，最新的在前
        rss_body_parts = ["以下待更新的包出现在 Arch 新闻中："]

        for match in rss_matches[: 3]:  # 最多显示3条，优先最新的
            date_str = match["date"].strftime("%Y-%m-%d") if match["date"] else "未知日期"
            # 截断标题以适应通知
            title_short = match["title"][:40] + "..." if len(match["title"]) > 40 else match["title"]
            rss_body_parts.append(f"• [{date_str}] {match['pkg']}: {title_short}")

        if len(rss_matches) > 3:
            rss_body_parts.append(f"  ...还有 {len(rss_matches) - 3} 条相关新闻")

        rss_body_parts.append("\n请在更新前查看新闻！")

        send_notification(
            "⚠️ 请检查 Arch Linux 新闻！",
            "\n".join(rss_body_parts),
            urgency="critical"
        )

        # 记录已通知的 RSS 标题
        for match in rss_matches: 
            if match["title"] not in notified_rss:
                notified_rss.append(match["title"])

        # 只保留最近 50 条已通知的 RSS 标题
        notified_rss = notified_rss[-50:]

    # 更新已通知记录
    new_notified_packages = notified_data.get("packages", {}).copy()
    for pkg, old_ver, new_ver in all_updates:
        new_notified_packages[pkg] = f"{old_ver}->{new_ver}"

    # 清理已不在更新列表中的包
    current_pkg_names = {pkg for pkg, _, _ in all_updates}
    new_notified_packages = {
        k: v for k, v in new_notified_packages.items()
        if k in current_pkg_names
    }

    save_notified_updates({
        "hash": compute_updates_hash(all_updates),
        "packages": new_notified_packages,
        "notified_rss": notified_rss
    })

    log("完成！")


if __name__ == "__main__":
    main()