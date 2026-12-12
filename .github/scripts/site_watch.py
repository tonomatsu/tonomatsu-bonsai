#!/usr/bin/env python3
"""盆栽 S-Cube ショップの更新監視スクリプト.

トップページの本文テキスト・リンク、および sitemap.xml の URL 一覧を取得し、
前回のスナップショットと比較する。差分があれば Markdown のレポートを出力する。

使い方: site_watch.py <state_dir> <report_path>
  - 差分あり: report_path にレポートを書き、終了コード 0、標準出力に "changed=true"
  - 差分なし/初回: 標準出力に "changed=false"
"""
import difflib
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

BASE_URL = "https://www.bonsai-s-cube-shop.com/"
UA = "Mozilla/5.0 (compatible; site-watch/1.0)"
MAX_SITEMAPS = 20


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as res:
        charset = res.headers.get_content_charset() or "utf-8"
        return res.status, res.read().decode(charset, errors="replace")


class PageParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.lines = []
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.add(normalize(urljoin(BASE_URL, href)))

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.skip_depth:
            return
        text = re.sub(r"\s+", " ", data).strip()
        if text:
            self.lines.append(text)


def normalize(url):
    # クエリ(追跡パラメータ等)とフラグメントを除いて比較ノイズを減らす
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def sitemap_urls():
    urls, queue, seen = set(), [urljoin(BASE_URL, "sitemap.xml")], set()
    while queue and len(seen) < MAX_SITEMAPS:
        sm = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        try:
            status, body = fetch(sm)
            root = ET.fromstring(body.encode("utf-8"))
        except Exception:
            continue
        for el in root.iter():
            if el.tag.endswith("loc") and el.text:
                loc = el.text.strip()
                if root.tag.endswith("sitemapindex"):
                    queue.append(loc)
                else:
                    urls.add(normalize(loc))
    return urls


def snapshot():
    _, html = fetch(BASE_URL)
    parser = PageParser()
    parser.feed(html)
    host = urlsplit(BASE_URL).netloc
    links = {u for u in parser.links if urlsplit(u).netloc == host}
    return {
        "text": parser.lines,
        "links": sorted(links),
        "sitemap": sorted(sitemap_urls()),
    }


def main():
    state_dir, report_path = sys.argv[1], sys.argv[2]
    os.makedirs(state_dir, exist_ok=True)
    state_file = os.path.join(state_dir, "snapshot.json")
    new = snapshot()

    old = None
    if os.path.exists(state_file):
        with open(state_file, encoding="utf-8") as f:
            old = json.load(f)
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=1)

    if old is None:
        print("初回実行: スナップショットを保存しました", file=sys.stderr)
        print("changed=false")
        return

    sections = []
    for key, title in (("sitemap", "サイト内ページ（sitemap）"), ("links", "トップページのリンク")):
        added = sorted(set(new[key]) - set(old.get(key, [])))
        removed = sorted(set(old.get(key, [])) - set(new[key]))
        if added or removed:
            body = [f"### {title}"]
            body += [f"- 🆕 追加: {u}" for u in added[:50]]
            body += [f"- ❌ 削除: {u}" for u in removed[:50]]
            sections.append("\n".join(body))

    diff = [
        l for l in difflib.unified_diff(old.get("text", []), new["text"], lineterm="", n=1)
        if not l.startswith(("---", "+++"))
    ]
    if diff:
        shown = "\n".join(diff[:200])
        more = f"\n…ほか {len(diff) - 200} 行" if len(diff) > 200 else ""
        sections.append(f"### トップページの文章の変化\n```diff\n{shown}{more}\n```")

    if not sections:
        print("changed=false")
        return

    report = f"{BASE_URL} に更新がありました。\n\n" + "\n\n".join(sections)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report)
    print("changed=true")


if __name__ == "__main__":
    main()
