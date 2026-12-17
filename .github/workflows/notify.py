"""테일즈런너 업데이트 게시판의 새 글을 디스코드 웹훅으로 알립니다."""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.sync_api import sync_playwright

LIST_URL = os.getenv("LIST_URL", "https://tr.rhaon.co.kr/news/updates?page=1")
# 게시글 주소를 가려내는 규칙. 글을 못 찾으면 이 값을 바꾸면 됩니다.
POST_PATTERN = os.getenv("POST_PATTERN") or r"/news/updates/[^?#]+|/news/updates\?(.*&)?(id|no|idx|seq)=\d+"
WEBHOOK = os.getenv("DISCORD_WEBHOOK_URL", "")
MODE = os.getenv("MODE", "normal")  # normal | check | test
STATE = Path("seen.json")


def fetch_links():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="ko-KR")
        response = page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        status = response.status if response else None
        links = page.eval_on_selector_all(
            "a[href]", "els => els.map(e => [e.getAttribute('href'), e.innerText])"
        )
        browser.close()
    print(f"접속 상태 코드: {status}, 링크 {len(links)}개")
    if status and status >= 400:
        sys.exit("게시판 접속에 실패했습니다.")
    return links


def find_posts(links):
    posts = {}
    for href, text in links:
        url = urljoin(LIST_URL, href)
        if not re.search(POST_PATTERN, url):
            continue
        # 목록 페이지 번호는 글 주소에서 빼서 같은 글이 중복 알림되지 않게 함
        parts = urlparse(url)
        query = "&".join(
            f"{k}={v[0]}" for k, v in parse_qs(parts.query).items() if k != "page"
        )
        url = parts._replace(query=query, fragment="").geturl()
        title = " ".join(text.split())[:200]
        if title and url not in posts:
            posts[url] = title
    return list(posts.items())  # 게시판 순서 (보통 최신 글이 위)


def send(url, title):
    body = json.dumps({
        "content": f"📢 **새 업데이트 소식**\n{title}\n{url}",
        "allowed_mentions": {"parse": []},
    }).encode()
    request = urllib.request.Request(
        WEBHOOK, data=body,
        headers={"Content-Type": "application/json", "User-Agent": "guild-news-bot"},
    )
    urllib.request.urlopen(request, timeout=30).close()


def main():
    links = fetch_links()
    posts = find_posts(links)
    if not posts:
        print("게시글을 찾지 못했습니다. 페이지의 링크 목록:")
        for href, text in links:
            print(f"  {href}  |  {' '.join(text.split())[:60]}")
        sys.exit(1)

    print(f"게시글 {len(posts)}개 발견")
    for url, title in posts:
        print(f"  {title} -> {url}")

    if MODE == "check":
        return
    if not WEBHOOK:
        sys.exit("DISCORD_WEBHOOK_URL 이 설정되지 않았습니다.")
    if MODE == "test":
        send(*posts[0])
        print("테스트 메시지를 보냈습니다.")
        return

    first_run = not STATE.exists()
    seen = [] if first_run else json.loads(STATE.read_text(encoding="utf-8"))
    new = [] if first_run else [p for p in posts if p[0] not in seen]
    if first_run:
        seen = [url for url, _ in posts]
        print("첫 실행: 기존 글은 알리지 않고 기록만 합니다.")

    def save():
        STATE.write_text(json.dumps(seen[-500:], ensure_ascii=False, indent=1), encoding="utf-8")

    save()
    for url, title in reversed(new):  # 오래된 글부터 전송
        send(url, title)
        seen.append(url)
        save()
        time.sleep(1)
    print(f"새 글 {len(new)}개 전송")


if __name__ == "__main__":
    main()
