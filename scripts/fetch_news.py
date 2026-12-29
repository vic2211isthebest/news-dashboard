import email.utils
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

TW_TZ = timezone(timedelta(hours=8))
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "topics.json")
OUTPUT_PATH = os.path.join(BASE_DIR, "docs", "data", "news.json")


def build_google_news_rss(query: str) -> str:
    encoded = urllib.parse.quote(query)
    return (
        f"https://news.google.com/rss/search?q={encoded}"
        "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    )


def normalize_title(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.lower())


def parse_pub_date(date_str: str) -> datetime:
    if not date_str:
        return datetime.now(TW_TZ)
    try:
        dt = email.utils.parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TW_TZ)
    except Exception:
        return datetime.now(TW_TZ)


def clean_title_and_source(raw_title: str, source_tag: str | None) -> tuple[str, str]:
    title = html.unescape(raw_title or "").strip()
    source = html.unescape(source_tag or "").strip()

    # Google News 標題常帶有「標題 - 媒體名稱」後綴，移除重複顯示
    if source and title.endswith(f" - {source}"):
        title = title[: -(len(source) + 3)].strip()
    elif not source and " - " in title:
        parts = title.rsplit(" - ", 1)
        if len(parts[1]) <= 25:
            title, source = parts[0].strip(), parts[1].strip()

    return title, source or "新聞來源"


def fetch_rss(url: str, max_items: int) -> list[dict]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (compatible; HourlyNewsDashboard/1.0; "
                "+https://github.com)"
            )
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    items = []
    seen_titles = set()

    for item in root.findall("./channel/item"):
        raw_title = item.findtext("title") or ""
        link = (item.findtext("link") or "").strip()
        pub_date_raw = item.findtext("pubDate") or ""
        source_el = item.find("source")
        source_text = source_el.text if source_el is not None else None

        if not raw_title or not link:
            continue

        title, source = clean_title_and_source(raw_title, source_text)
        norm = normalize_title(title)
        if norm in seen_titles:
            continue
        seen_titles.add(norm)

        dt = parse_pub_date(pub_date_raw)
        items.append(
            {
                "title": title,
                "source": source,
                "link": link,
                "published_at": dt.isoformat(),
                "published_ts": int(dt.timestamp()),
            }
        )

    items.sort(key=lambda x: x["published_ts"], reverse=True)
    return items[:max_items]


def main() -> None:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

    max_items = int(config.get("max_items_per_topic", 15))
    now = datetime.now(TW_TZ)

    output = {
        "updated_at": now.isoformat(),
        "updated_ts": int(now.timestamp()),
        "topics": [],
    }

    for topic in config.get("topics", []):
        rss_url = topic.get("rss_url") or build_google_news_rss(topic["query"])
        entry = {
            "id": topic["id"],
            "name": topic["name"],
            "items": [],
            "error": None,
        }
        try:
            entry["items"] = fetch_rss(rss_url, max_items)
        except Exception as exc:
            entry["error"] = str(exc)
            print(f"[WARN] Failed to fetch '{topic['name']}': {exc}")

        output["topics"].append(entry)

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    total = sum(len(t["items"]) for t in output["topics"])
    print(f"[OK] Saved {total} items across {len(output['topics'])} topics.")


if __name__ == "__main__":
    main()
