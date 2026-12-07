#!/usr/bin/env python3
"""yokohama-j.com/newface/ の新人追加を検知して Gmail で通知する。"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import smtplib
import subprocess
import sys
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

URL = "https://yokohama-j.com/newface/"
BASE = "https://yokohama-j.com"
KEYCHAIN_SERVICE = "page-watcher-gmail"
STATE_FILE = Path(__file__).resolve().parent / "state.json"

ENTRY_RE = re.compile(
    r'<a href="(/cast/detail/(\d+)/)">.*?'
    r'<div class="day">(.*?)</div>.*?'
    r'<div class="name"><span>(.*?)</span>\s*(\(\d+\))?',
    re.S,
)


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) page-watcher"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read().decode("utf-8", errors="replace")


def parse_entries(page: str) -> list[dict]:
    entries, seen = [], set()
    for path, cast_id, day, name, age in ENTRY_RE.findall(page):
        if cast_id in seen:
            continue
        seen.add(cast_id)
        entries.append({
            "id": cast_id,
            "name": html.unescape(name.strip()) + (age or ""),
            "day": html.unescape(day.strip()),
            "url": BASE + path,
        })
    return entries


def load_known_ids() -> set[str] | None:
    if not STATE_FILE.exists():
        return None
    return set(json.loads(STATE_FILE.read_text(encoding="utf-8"))["known_ids"])


def save_known_ids(ids: set[str]) -> None:
    data = {"known_ids": sorted(ids, key=int), "updated_at": datetime.now().isoformat(timespec="seconds")}
    STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def mail_addresses() -> tuple[str, str]:
    mail_to = os.environ["MAIL_TO"]
    return mail_to, os.environ.get("MAIL_FROM") or mail_to


def gmail_password(account: str) -> str:
    if os.environ.get("GMAIL_APP_PASSWORD"):
        return os.environ["GMAIL_APP_PASSWORD"]
    return subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def send_mail(subject: str, body: str) -> None:
    mail_to, mail_from = mail_addresses()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = mail_to
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(mail_from, gmail_password(mail_from))
        smtp.send_message(msg)


def notify(new_entries: list[dict]) -> None:
    lines = [f"・{e['name']}　{e['day']}\n  {e['url']}" for e in new_entries]
    body = "新入生ページに新しい人が追加されました。\n\n" + "\n\n".join(lines) + f"\n\n一覧: {URL}\n"
    names = "、".join(e["name"] for e in new_entries)
    send_mail(f"【新入生】{len(new_entries)}人追加: {names}", body)


def check() -> int:
    try:
        entries = parse_entries(fetch(URL))
    except Exception as e:
        # 一時的な取得失敗でジョブを失敗扱いにすると GitHub から失敗通知が届くため、警告に留めて次回に任せる
        log(f"::warning::取得失敗（次回再試行）: {e}")
        return 0
    if not entries:
        log("一覧を抽出できませんでした（ページ構造の変更の可能性）。状態は更新しません")
        return 1

    current = {e["id"] for e in entries}
    known = load_known_ids()
    if known is None:
        save_known_ids(current)
        log(f"初回実行: {len(current)}件を基準として保存しました")
        return 0

    new_entries = [e for e in entries if e["id"] not in known]
    if not new_entries:
        log(f"変化なし（{len(current)}件）")
        return 0

    try:
        notify(new_entries)
    except Exception as e:
        log(f"メール送信失敗（次回再送します）: {e}")
        return 1
    save_known_ids(known | current)
    log("通知しました: " + ", ".join(f"{e['name']}({e['id']})" for e in new_entries))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-mail", action="store_true", help="テストメールを送信する")
    parser.add_argument("--dry-run", action="store_true", help="抽出結果を表示するだけ")
    args = parser.parse_args()

    if args.test_mail:
        send_mail("【page-watcher】テスト送信", f"通知設定のテストです。\n監視対象: {URL}\n")
        log("テストメールを送信しました")
        return 0
    if args.dry_run:
        for e in parse_entries(fetch(URL)):
            print(e["id"], e["name"], e["day"], e["url"])
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
