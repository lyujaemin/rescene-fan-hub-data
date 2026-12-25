#!/usr/bin/env python3
"""Multi-source RESCENE Fan Hub static JSON collector for GitHub Actions.

Collects real-time RESCENE updates from:
  1. Official YouTube RSS (@RESCENE_official, @helloiamwoninicetomeetyou)
  2. Blip Real-Time K-POP Schedule (structured SSR JSON with multi-day events)
  3. REMINE'S Official Calendar Aggregator (direct Mnet Plus / SNS / official links)
  4. Google News Korean RSS (pop-ups, brand collabs, concerts, awards, breaking news)
  5. Optional Gemini Helium (gemini-helium) AI event extractor when GEMINI_API_KEY is set
  6. Curated verified ongoing events (data/curated_events.json)
  7. Annual RESCENE debut & member birthdays

Outputs:
  - data/bundle.json
  - data/feed.json
  - data/schedules.json
"""

from __future__ import annotations

import argparse
import email.utils
import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
UTC = timezone.utc

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MEMBERS: list[dict[str, Any]] = [
    {"code": "WONI", "ko": "원이", "en": "WONI", "month": 5, "day": 25, "kw": ["원이", "woni", "안원잘부"]},
    {"code": "LIV", "ko": "리브", "en": "LIV", "month": 10, "day": 11, "kw": ["리브", "liv"]},
    {"code": "MINAMI", "ko": "미나미", "en": "MINAMI", "month": 11, "day": 29, "kw": ["미나미", "minami"]},
    {"code": "MAY", "ko": "메이", "en": "MAY", "month": 8, "day": 19, "kw": ["메이", "may"]},
    {"code": "ZENA", "ko": "제나", "en": "ZENA", "month": 11, "day": 27, "kw": ["제나", "zena"]},
]


def http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=KST)
    except ValueError:
        return None


def detect_single_member(text: str, source_channel: str = "") -> str | None:
    lower = text.lower()
    matched = []
    for m in MEMBERS:
        for kw in m["kw"]:
            if kw.isascii():
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", lower):
                    matched.append(m["code"])
                    break
            elif kw in lower:
                matched.append(m["code"])
                break
    if len(matched) == 1:
        return matched[0]
    if not matched and source_channel == "YOUTUBE_WONI":
        return "WONI"
    return None


def classify_schedule_category(title: str, desc: str = "", blip_type_id: int | None = None) -> str:
    t_lower = title.lower()
    text = f"{title} {desc}".lower()
    if any(k in t_lower for k in ("생일", "기념일", "데뷔", "주년", "1000일", "수상", "birthday", "anniversary")):
        return "ANNIVERSARY"
    if any(k in t_lower for k in ("티켓팅", "사전녹화", "사전 녹화", "사녹", "선예매", "일반 예매", "일반예매", "예매", "응모", "ticket")):
        return "TICKETING"
    if any(k in t_lower for k in ("콘서트", "notes : blooming", "쇼케이스", "페스티벌", "가요대전", "가요대제전", "골든디스크", "어워즈", "연예대상", "aaa ", "mama", "concert", "festival", "awards", "music bank global")):
        return "CONCERT"
    if any(k in t_lower for k in ("팬사인회", "사인회", "팬싸", "영상통화", "영통", "팬미팅", "fansign")):
        return "FANSIGN"
    if any(k in text for k in ("팝업", "pop-up", "popup", "포토이즘", "photoism", "스내피즘", "굿즈", "시즌그리팅", "앨범", "발매", "럭키드로우", "md", "예약판매", "스토어")):
        return "GOODS_RELEASE"
    if any(k in t_lower for k in ("라이브", "[live]", "youtube", "유튜브", "안원잘부", "behind", "비하인드", "up코노", "대기실꾸미기", "리무진서비스")):
        return "YOUTUBE_LIVE"
    if blip_type_id == 4:
        return "ANNIVERSARY"
    if blip_type_id == 3:
        return "GOODS_RELEASE"
    if blip_type_id == 5:
        return "CONCERT"
    if blip_type_id == 6:
        return "GOODS_RELEASE"
    return "BROADCAST"


def classify_trust_badge(source_url: str | None, title: str, default_badge: str = "OFFICIAL") -> str:
    text = title.lower()
    url = (source_url or "").lower()
    if any(k in text for k in ("팝업", "pop-up", "popup", "포토이즘", "photoism", "콜라보", "협업", "디아스", "와키윌리")):
        return "POPUP_COLLAB"
    if any(host in url for host in ("artist.mnetplus.world", "mnetplus.world", "youtube.com", "youtu.be", "instagram.com", "x.com", "twitter.com", "themuze.kr", "reministore.com", "helloiamwoni.com")):
        return "OFFICIAL"
    return default_badge


def normalize_title_key(title: str) -> str:
    cleaned = re.sub(r"[\[\]<>〈〉「」『』()·\-\s'\"‘’“”?!🏆🤍🩵💜🤨&]+", "", title.lower())
    cleaned = (
        cleaned.replace("rescene", "리센느")
        .replace("musicbankglobalfestival", "뮤직뱅크글로벌페스티벌")
        .replace("kbs2", "")
        .replace("notice", "")
        .replace("ticket", "")
        .replace("mc", "")
        .replace("시상자", "")
    )
    return cleaned[:28]


# ---------------------------------------------------------------------------
# 1. Official YouTube RSS (@RESCENE_official, @helloiamwoninicetomeetyou)
# ---------------------------------------------------------------------------
def resolve_youtube_channel_id(handle: str) -> str | None:
    try:
        html = http_get_text(f"https://www.youtube.com/{handle}", timeout=12)
        for pat in (
            r'"channelId":"(UC[0-9A-Za-z_-]{20,})"',
            r'https://www\.youtube\.com/channel/(UC[0-9A-Za-z_-]{20,})',
        ):
            m = re.search(pat, html)
            if m:
                return m.group(1)
    except Exception as exc:
        print(f"[WARN] YouTube handle resolve failed ({handle}): {exc}")
    return None


def collect_youtube_rss() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    feeds: list[dict[str, Any]] = []
    schedules: list[dict[str, Any]] = []
    live_banner: dict[str, Any] | None = None

    targets = [
        ("@RESCENE_official", "YOUTUBE_OFFICIAL", "RESCENE 공식 유튜브"),
        ("@helloiamwoninicetomeetyou", "YOUTUBE_WONI", "안원잘부 공식 유튜브"),
    ]
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/",
    }

    for handle, channel, channel_label in targets:
        cid = resolve_youtube_channel_id(handle)
        if not cid:
            continue
        try:
            xml_text = http_get_text(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}", timeout=12)
            root = ET.fromstring(xml_text)
        except Exception as exc:
            print(f"[WARN] YouTube RSS fetch failed ({handle}): {exc}")
            continue

        for entry in root.findall("atom:entry", ns)[:15]:
            vid = entry.findtext("yt:videoId", default="", namespaces=ns).strip()
            title = entry.findtext("atom:title", default="", namespaces=ns).strip()
            pub_raw = entry.findtext("atom:published", default="", namespaces=ns).strip()
            link_el = entry.find("atom:link", ns)
            link = (link_el.attrib.get("href") if link_el is not None else "") or f"https://www.youtube.com/watch?v={vid}"
            thumb_el = entry.find(".//media:thumbnail", ns)
            thumb = (thumb_el.attrib.get("url") if thumb_el is not None else "") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            pub_dt = parse_iso_dt(pub_raw) or datetime.now(UTC)

            if not vid or not title:
                continue

            member_tag = detect_single_member(title, channel)
            item = {
                "id": f"yt_{vid}",
                "sourceChannel": channel,
                "category": "YOUTUBE",
                "trustBadge": "OFFICIAL",
                "title": title,
                "summary": channel_label,
                "contentUrl": link,
                "thumbnailUrl": thumb,
                "publishedAt": iso_utc(pub_dt),
                "isLive": False,
                "memberTag": member_tag,
            }
            feeds.append(item)

            schedules.append(
                {
                    "id": f"sched_yt_{vid}",
                    "title": title,
                    "description": channel_label,
                    "category": "YOUTUBE_LIVE",
                    "trustBadge": "OFFICIAL",
                    "startTime": iso_utc(pub_dt),
                    "endTime": None,
                    "isAllDay": False,
                    "location": channel_label,
                    "sourceUrl": link,
                }
            )

    return feeds, schedules, live_banner


# ---------------------------------------------------------------------------
# 2. Blip Real-Time K-POP Schedule (SSR RSC JSON)
# ---------------------------------------------------------------------------
def collect_blip_schedules() -> list[dict[str, Any]]:
    url = "https://blip.kr/artists/RESCENE/schedule"
    events: list[dict[str, Any]] = []
    try:
        html = http_get_text(url, timeout=18)
    except Exception as exc:
        print(f"[WARN] Blip schedule fetch failed: {exc}")
        return events

    chunks = re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html, re.S)
    raw_items: list[dict[str, Any]] = []
    for raw_json_str in chunks:
        if "scheduleId" not in raw_json_str:
            continue
        try:
            decoded = json.loads(raw_json_str)
        except Exception:
            continue
        idx = decoded.find('{"state":{"mutations"')
        while idx != -1:
            depth = 0
            in_str = False
            esc = False
            end = idx
            for i in range(idx, len(decoded)):
                ch = decoded[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            end = i + 1
                            break
            try:
                obj = json.loads(decoded[idx:end])
                for q in obj.get("state", {}).get("queries", []):
                    data = q.get("state", {}).get("data")
                    if isinstance(data, list) and data and isinstance(data[0], dict) and "scheduleId" in data[0]:
                        raw_items.extend(data)
            except Exception:
                pass
            idx = decoded.find('{"state":{"mutations"', end)

    seen_ids: set[str] = set()
    for it in raw_items:
        sid = str(it.get("scheduleId") or "")
        title = str(it.get("title") or "").strip()
        start_dt = parse_iso_dt(it.get("startTime"))
        if not sid or not title or not start_dt:
            continue
        if sid in seen_ids:
            continue
        seen_ids.add(sid)

        end_dt = parse_iso_dt(it.get("endTime"))
        is_all_day = bool(it.get("isAllday"))
        message = str(it.get("message") or "").strip()
        type_id = it.get("typeId") if isinstance(it.get("typeId"), int) else None

        # Extract embedded URL from contents if present
        source_url = url
        for c in it.get("contents") or []:
            if not isinstance(c, dict):
                continue
            item_obj = c.get("item")
            if isinstance(item_obj, dict):
                for candidate_key in ("url", "link"):
                    u = item_obj.get(candidate_key)
                    if isinstance(u, str) and u.startswith("http"):
                        source_url = u
                        break
                link_obj = item_obj.get("link")
                if isinstance(link_obj, dict) and isinstance(link_obj.get("url"), str) and link_obj["url"].startswith("http"):
                    source_url = link_obj["url"]
                    break

        # Clean up multi-day vs single-day endTime
        end_iso: str | None = None
        if end_dt and end_dt > start_dt:
            end_iso = iso_utc(end_dt)

        desc_summary = re.sub(r"\s+", " ", message)[:220] if message else None
        category = classify_schedule_category(title, message, blip_type_id=type_id)
        trust_badge = classify_trust_badge(source_url, title, default_badge="OFFICIAL")

        events.append(
            {
                "id": f"blip_{sid}",
                "title": title,
                "description": desc_summary,
                "category": category,
                "trustBadge": trust_badge,
                "startTime": iso_utc(start_dt),
                "endTime": end_iso,
                "isAllDay": is_all_day,
                "location": None,
                "sourceUrl": source_url,
            }
        )
    return events


# ---------------------------------------------------------------------------
# 3. REMINE'S Official Calendar Aggregator (direct Mnet Plus & SNS URLs)
# ---------------------------------------------------------------------------
def collect_reminder_schedules(now_kst: datetime) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    # Fetch current month, +1 month, +2 months
    year, month = now_kst.year, now_kst.month
    months: list[tuple[int, int]] = []
    for offset in (0, 1, 2):
        m = month + offset
        y = year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
        months.append((y, m))

    for y, m in months:
        page_url = f"https://reminder.io.kr/schedule/{y:04d}-{m:02d}/"
        try:
            html = http_get_text(page_url, timeout=15)
        except Exception as exc:
            print(f"[WARN] Reminder fetch failed ({page_url}): {exc}")
            continue

        soup = BeautifulSoup(html, "html.parser")
        for li in soup.select("li"):
            full_text = " ".join(li.get_text(" ", strip=True).split())
            dm = re.search(r"(\d{4})\.(\d{2})\.(\d{2})\s*·\s*(시간 미정|\d{2}:\d{2})\s*(.+)", full_text)
            if not dm:
                continue
            yr, mo, dy, time_str, rest = int(dm.group(1)), int(dm.group(2)), int(dm.group(3)), dm.group(4), dm.group(5)

            # Separate title from trailing metadata like "공연 · 공식 캘린더 · 블립 · 출처 보기"
            title = re.split(
                r"\s+(?:방송|공연|행사|팬사인회|예매|공지|기념일|발매|기타)\s*·",
                rest,
                maxsplit=1,
            )[0].strip()
            if not title:
                continue

            is_all_day = time_str == "시간 미정"
            if is_all_day:
                start_dt = datetime(yr, mo, dy, 0, 0, tzinfo=KST)
            else:
                hh, mm = map(int, time_str.split(":"))
                start_dt = datetime(yr, mo, dy, hh, mm, tzinfo=KST)

            # Prefer external official links (not /#/event/...)
            source_url = page_url
            for a in li.select("a[href]"):
                href = str(a.get("href") or "").strip()
                if href.startswith("http") and "reminder.io.kr" not in href:
                    source_url = href
                    break

            is_official_cal = "공식 캘린더" in rest
            trust_badge = classify_trust_badge(
                source_url,
                title,
                default_badge="OFFICIAL" if is_official_cal else "NEWS",
            )
            category = classify_schedule_category(title, rest)
            eid = hashlib.md5(f"{yr}-{mo}-{dy}-{normalize_title_key(title)}".encode()).hexdigest()[:12]

            events.append(
                {
                    "id": f"rem_{eid}",
                    "title": title,
                    "description": "공식 캘린더 수집 일정" if is_official_cal else None,
                    "category": category,
                    "trustBadge": trust_badge,
                    "startTime": iso_utc(start_dt),
                    "endTime": None,
                    "isAllDay": is_all_day,
                    "location": None,
                    "sourceUrl": source_url,
                }
            )
    return events


# ---------------------------------------------------------------------------
# 4. Google News Korean RSS (Pop-ups, Collaborations, Concerts, Breaking News)
# ---------------------------------------------------------------------------
def collect_google_news_rss(now_kst: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    queries = [
        ("리센느 팝업 OR 팝업스토어", "POPUP_COLLAB", "GOODS"),
        ("리센느 콘서트 OR 팬사인회 OR 시상식 OR 컴백", "NEWS", "NOTICE"),
        ("리센느", "NEWS", "NOTICE"),
    ]
    feed_items: list[dict[str, Any]] = []
    extracted_schedules: list[dict[str, Any]] = []
    seen_title_keys: set[str] = set()
    cutoff = now_kst - timedelta(days=21)

    for query, default_badge, default_cat in queries:
        rss_url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(query)
            + "&hl=ko&gl=KR&ceid=KR:ko"
        )
        try:
            xml_text = http_get_text(rss_url, timeout=15)
            root = ET.fromstring(xml_text)
        except Exception as exc:
            print(f"[WARN] Google News RSS failed ({query}): {exc}")
            continue

        for item in root.findall(".//item")[:25]:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            if not raw_title or not link:
                continue

            # Ensure article is genuinely about K-POP group RESCENE
            if not any(k in raw_title.lower() for k in ("리센느", "rescene", "안원잘부", "레미니")):
                continue

            try:
                pub_dt = email.utils.parsedate_to_datetime(pub_raw)
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=UTC)
            except Exception:
                pub_dt = now_kst.astimezone(UTC)

            if pub_dt < cutoff.astimezone(UTC):
                continue

            # Split "Headline - Publisher"
            parts = raw_title.rsplit(" - ", 1)
            headline = parts[0].strip()
            publisher = parts[1].strip() if len(parts) == 2 else "언론 보도"

            tkey = normalize_title_key(headline)
            if tkey in seen_title_keys:
                continue
            seen_title_keys.add(tkey)

            is_popup = any(k in headline.lower() for k in ("팝업", "pop-up", "popup", "향수", "협업", "콜라보", "포토이즘"))
            badge = "POPUP_COLLAB" if is_popup else default_badge
            source_ch = "POPUP_COLLAB" if is_popup else "NEWS"
            category = "GOODS" if is_popup else default_cat
            member_tag = detect_single_member(headline)
            fid = hashlib.md5(f"gnews_{tkey}".encode()).hexdigest()[:12]

            feed_items.append(
                {
                    "id": f"news_{fid}",
                    "sourceChannel": source_ch,
                    "category": category,
                    "trustBadge": badge,
                    "title": headline,
                    "summary": f"{publisher} · 실시간 기사",
                    "contentUrl": link,
                    "thumbnailUrl": None,
                    "publishedAt": iso_utc(pub_dt),
                    "isLive": False,
                    "memberTag": member_tag,
                }
            )

            # Deterministic popup end-date extraction from Korean press headlines (e.g. "성수서 27일까지", "12.17~12.27")
            if is_popup:
                pub_kst = pub_dt.astimezone(KST)
                range_m = re.search(r"(\d{1,2})\s*[./월]\s*(\d{1,2})일?\s*[~–\-]\s*(?:(\d{1,2})\s*[./월]\s*)?(\d{1,2})일?", headline)
                until_m = re.search(r"(?:(\d{1,2})월\s*)?(\d{1,2})일까지", headline)
                if range_m:
                    sm, sd = int(range_m.group(1)), int(range_m.group(2))
                    em = int(range_m.group(3)) if range_m.group(3) else sm
                    ed = int(range_m.group(4))
                    try:
                        s_dt = datetime(pub_kst.year, sm, sd, 10, 0, tzinfo=KST)
                        e_yr = pub_kst.year + (1 if em < sm else 0)
                        e_dt = datetime(e_yr, em, ed, 20, 0, tzinfo=KST)
                        extracted_schedules.append(
                            {
                                "id": f"news_popup_{fid}",
                                "title": headline,
                                "description": f"{publisher} 보도 기반 팝업 일정",
                                "category": "GOODS_RELEASE",
                                "trustBadge": "POPUP_COLLAB",
                                "startTime": iso_utc(s_dt),
                                "endTime": iso_utc(e_dt),
                                "isAllDay": True,
                                "location": "성수동" if "성수" in headline else None,
                                "sourceUrl": link,
                            }
                        )
                    except ValueError:
                        pass
                elif until_m:
                    em = int(until_m.group(1)) if until_m.group(1) else pub_kst.month
                    ed = int(until_m.group(2))
                    try:
                        e_yr = pub_kst.year + (1 if em < pub_kst.month else 0)
                        e_dt = datetime(e_yr, em, ed, 20, 0, tzinfo=KST)
                        s_dt = datetime(pub_kst.year, pub_kst.month, pub_kst.day, 10, 0, tzinfo=KST)
                        if e_dt >= s_dt:
                            extracted_schedules.append(
                                {
                                    "id": f"news_popup_{fid}",
                                    "title": headline,
                                    "description": f"{publisher} 보도 기반 팝업 일정",
                                    "category": "GOODS_RELEASE",
                                    "trustBadge": "POPUP_COLLAB",
                                    "startTime": iso_utc(s_dt),
                                    "endTime": iso_utc(e_dt),
                                    "isAllDay": True,
                                    "location": "성수동" if "성수" in headline else None,
                                    "sourceUrl": link,
                                }
                            )
                    except ValueError:
                        pass

    return feed_items[:30], extracted_schedules


# ---------------------------------------------------------------------------
# 5. Optional Gemini Helium AI Event Extractor (runs in Actions if GEMINI_API_KEY set)
# ---------------------------------------------------------------------------
def extract_events_with_gemini_helium(
    news_items: list[dict[str, Any]],
    now_kst: datetime,
) -> list[dict[str, Any]]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or not news_items:
        return []

    headlines_block = "\n".join(
        f"- ({it['publishedAt'][:10]}) {it['title']} | url={it['contentUrl']}"
        for it in news_items[:20]
    )
    prompt = f"""오늘 날짜(KST): {now_kst.strftime('%Y-%m-%d')}
아래는 K-POP 걸그룹 RESCENE(리센느) 관련 최신 뉴스 헤드라인입니다.
실제로 운영 중이거나 다가오는 팝업스토어, 단독 콘서트, 방송/시상식 출연, 팬사인회, 콜라보 이벤트 중 날짜가 파악 가능한 것만 JSON 배열로 추출하세요.
날짜를 알 수 없거나 단순 가십/논란 기사는 제외하세요.

반드시 아래 JSON 형식만 출력하세요:
[
  {{
    "title": "이벤트/팝업 공식 명칭",
    "description": "간단 설명",
    "category": "GOODS_RELEASE | CONCERT | BROADCAST | FANSIGN | TICKETING",
    "trustBadge": "POPUP_COLLAB | NEWS | OFFICIAL",
    "startDate": "YYYY-MM-DD",
    "endDate": "YYYY-MM-DD 또는 null",
    "location": "장소 또는 null",
    "sourceUrl": "기사 URL"
  }}
]

[헤드라인 목록]
{headlines_block}
"""
    models_to_try = [
        ("gemini-helium", 0.0),
        ("gemini-helium", 2.5),
        ("gemini-3.5-flash-lite", 1.0),
    ]

    for idx, (model_id, delay_sec) in enumerate(models_to_try):
        if delay_sec > 0:
            time.sleep(delay_sec)
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
        body = json.dumps(
            {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "maxOutputTokens": 4096,
                    "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                    "responseMimeType": "application/json",
                },
            }
        ).encode("utf-8")

        try:
            req = urllib.request.Request(
                endpoint,
                data=body,
                headers={
                    "x-goog-api-key": api_key,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=75) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="ignore"))

            parts = payload.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            text = "\n".join(
                p.get("text", "") for p in parts if not p.get("thought") and isinstance(p.get("text"), str)
            ).strip()
            m = re.search(r"\[[\s\S]*\]", text)
            if not m:
                print(f"[OK] Gemini ({model_id}) responded (0 extractable dated events in current headlines)")
                return []
            parsed = json.loads(m.group(0))
            out: list[dict[str, Any]] = []
            for entry in parsed:
                if not isinstance(entry, dict):
                    continue
                title = str(entry.get("title") or "").strip()
                s_raw = str(entry.get("startDate") or "").strip()
                e_raw = str(entry.get("endDate") or "").strip()
                if not title or not re.match(r"^\d{4}-\d{2}-\d{2}$", s_raw):
                    continue
                s_dt = datetime.strptime(s_raw, "%Y-%m-%d").replace(hour=10, tzinfo=KST)
                e_dt = None
                if re.match(r"^\d{4}-\d{2}-\d{2}$", e_raw):
                    e_dt = datetime.strptime(e_raw, "%Y-%m-%d").replace(hour=20, tzinfo=KST)
                eid = hashlib.md5(f"ai_{s_raw}_{normalize_title_key(title)}".encode()).hexdigest()[:12]
                out.append(
                    {
                        "id": f"ai_sched_{eid}",
                        "title": title,
                        "description": str(entry.get("description") or "").strip() or None,
                        "category": entry.get("category") or classify_schedule_category(title),
                        "trustBadge": entry.get("trustBadge") or "NEWS",
                        "startTime": iso_utc(s_dt),
                        "endTime": iso_utc(e_dt) if e_dt and e_dt >= s_dt else None,
                        "isAllDay": True,
                        "location": entry.get("location") or None,
                        "sourceUrl": entry.get("sourceUrl") or None,
                    }
                )
            print(f"[OK] Gemini ({model_id}) verified! Extracted {len(out)} dated event(s) from press headlines.")
            return out
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="ignore")[:300]
            except Exception:
                pass
            print(f"[WARN] Gemini ({model_id}) attempt {idx + 1} HTTP {exc.code}: {err_body}")
            if exc.code in (400, 401, 403):
                return []
        except Exception as exc:
            print(f"[WARN] Gemini ({model_id}) attempt {idx + 1} failed: {exc}")

    return []


# ---------------------------------------------------------------------------
# 5B. Official Online Store Product Detector (reministore.com & helloiamwoni.com)
# ---------------------------------------------------------------------------
def _parse_cafe24_date_from_img(img_url: str, fallback_dt: datetime) -> datetime:
    m8 = re.search(r"/(20\d{2})(\d{2})(\d{2})/", img_url)
    if m8:
        try:
            return datetime(int(m8.group(1)), int(m8.group(2)), int(m8.group(3)), 10, 0, tzinfo=KST)
        except ValueError:
            pass
    m6 = re.search(r"/(20\d{2})(\d{2})/", img_url)
    if m6:
        try:
            return datetime(int(m6.group(1)), int(m6.group(2)), 1, 10, 0, tzinfo=KST)
        except ValueError:
            pass
    return fallback_dt


def _normalize_url(base: str, raw: str | None) -> str | None:
    if not raw:
        return None
    val = html.unescape(raw).strip()
    if val.startswith("//"):
        return "https:" + val
    if val.startswith("/"):
        return base.rstrip("/") + val
    if val.startswith("http"):
        return val
    return None


def collect_official_store_products(now_kst: datetime) -> list[dict[str, Any]]:
    targets = [
        {
            "store_id": "remini",
            "label": "레미니 스토어",
            "base": "https://reministore.com",
            "url": "https://reministore.com/",
            "default_member": None,
            "limit": 8,
        },
        {
            "store_id": "woni",
            "label": "안원잘부 공식몰",
            "base": "https://helloiamwoni.com",
            "url": "https://helloiamwoni.com/product/list.html?cate_no=42",
            "default_member": "WONI",
            "limit": 8,
        },
    ]

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for target in targets:
        try:
            raw_html = http_get_text(target["url"], timeout=15)
        except Exception as exc:
            print(f"[WARN] Official store fetch failed ({target['label']}): {exc}")
            continue

        extracted: list[dict[str, Any]] = []
        for m in re.finditer(r'<li[^>]+id="anchorBoxId_(\d+)"[^>]*>(.*?)</li>', raw_html, re.S):
            pid, block = m.group(1), m.group(2)
            href_m = re.search(r'href="(/product/[^"]+)"', block)
            if not href_m:
                continue
            product_url = _normalize_url(target["base"], href_m.group(1))
            if not product_url:
                continue

            img_url: str | None = None
            title = ""
            img_m1 = re.search(r'<img[^>]+src="([^"]*(?:product|cafe24)[^"]+)"[^>]*alt="([^"]*)"', block, re.I)
            img_m2 = re.search(r'<img[^>]+alt="([^"]*)"[^>]+src="([^"]*(?:product|cafe24)[^"]+)"', block, re.I)
            if img_m1:
                img_url = _normalize_url(target["base"], img_m1.group(1))
                title = html.unescape(img_m1.group(2)).strip()
            elif img_m2:
                title = html.unescape(img_m2.group(1)).strip()
                img_url = _normalize_url(target["base"], img_m2.group(2))

            if not title:
                name_m = re.search(r'class="name"[^>]*>.*?<a[^>]*>(.*?)</a>', block, re.S | re.I)
                if name_m:
                    title = re.sub(r"<[^>]+>", " ", name_m.group(1))
                    title = re.sub(r"^\s*상품명\s*:\s*", "", html.unescape(title)).strip()

            if not title or len(title) < 2:
                continue

            price_m = re.search(r"([\d,]+)\s*원", block)
            price_str = f" · {price_m.group(0)}" if price_m else ""
            fid = f"store_{target['store_id']}_{pid}"
            if fid in seen_ids:
                continue
            seen_ids.add(fid)

            pub_dt = _parse_cafe24_date_from_img(img_url or "", now_kst - timedelta(days=2))
            if pub_dt > now_kst:
                pub_dt = now_kst

            extracted.append(
                {
                    "id": fid,
                    "sourceChannel": "POPUP_COLLAB",
                    "category": "GOODS",
                    "trustBadge": "OFFICIAL",
                    "title": f"[{target['label']}] {title}",
                    "summary": f"{target['label']} 공식 굿즈{price_str}",
                    "contentUrl": product_url,
                    "thumbnailUrl": img_url,
                    "publishedAt": iso_utc(pub_dt),
                    "isLive": False,
                    "memberTag": target["default_member"] or detect_single_member(title),
                }
            )

        if not extracted:
            for m in re.finditer(
                r'<a[^>]+href="(/product/[^/"]+/(\d+)/[^"]*)"[^>]*>\s*<img[^>]+src="([^"]+)"[^>]+alt="([^"]+)"',
                raw_html,
                re.I | re.S,
            ):
                href, pid, raw_img, raw_alt = m.group(1), m.group(2), m.group(3), m.group(4)
                fid = f"store_{target['store_id']}_{pid}"
                if fid in seen_ids:
                    continue
                seen_ids.add(fid)
                product_url = _normalize_url(target["base"], href)
                img_url = _normalize_url(target["base"], raw_img)
                title = html.unescape(raw_alt).strip()
                if not product_url or not title:
                    continue
                pub_dt = _parse_cafe24_date_from_img(img_url or "", now_kst - timedelta(days=2))
                if pub_dt > now_kst:
                    pub_dt = now_kst
                extracted.append(
                    {
                        "id": fid,
                        "sourceChannel": "POPUP_COLLAB",
                        "category": "GOODS",
                        "trustBadge": "OFFICIAL",
                        "title": f"[{target['label']}] {title}",
                        "summary": f"{target['label']} 공식 MD 상품",
                        "contentUrl": product_url,
                        "thumbnailUrl": img_url,
                        "publishedAt": iso_utc(pub_dt),
                        "isLive": False,
                        "memberTag": target["default_member"] or detect_single_member(title),
                    }
                )

        extracted.sort(key=lambda x: (x["publishedAt"], x["id"]), reverse=True)
        items.extend(extracted[: target["limit"]])

    if items:
        print(f"[OK] Official stores collected {len(items)} product(s) from reministore & helloiamwoni.")
    return items


# ---------------------------------------------------------------------------
# 5C. Official Meta Instagram Graph API (Business Discovery — 100% ToS Compliant)
# ---------------------------------------------------------------------------
def collect_instagram_business_discovery(now_kst: datetime) -> list[dict[str, Any]]:
    access_token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    if not access_token or not ig_user_id:
        return []

    targets = [
        ("rescene_official", "RESCENE 공식 인스타"),
        ("remini.friends", "레미니 공식 인스타"),
    ]
    items: list[dict[str, Any]] = []
    graph_version = os.environ.get("META_GRAPH_VERSION", "v22.0").strip() or "v22.0"

    for username, label in targets:
        fields = (
            f"business_discovery.username({username})"
            "{username,name,media.limit(12){id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,timestamp}}"
        )
        qs = urllib.parse.urlencode({"fields": fields, "access_token": access_token})
        url = f"https://graph.facebook.com/{graph_version}/{ig_user_id}?{qs}"
        try:
            raw = http_get_text(url, timeout=20)
            payload = json.loads(raw)
        except urllib.error.HTTPError as exc:
            err_msg = ""
            try:
                err_msg = exc.read().decode("utf-8", errors="ignore")[:240]
            except Exception:
                pass
            print(f"[WARN] Instagram Business Discovery ({username}) HTTP {exc.code}: {err_msg}")
            continue
        except Exception as exc:
            print(f"[WARN] Instagram Business Discovery ({username}) failed: {exc}")
            continue

        bd = payload.get("business_discovery") or {}
        media_list = (bd.get("media") or {}).get("data") or []
        for post in media_list:
            pid = str(post.get("id") or "").strip()
            permalink = str(post.get("permalink") or "").strip()
            if not pid or not permalink:
                continue
            caption = str(post.get("caption") or "").strip()
            first_line = next((ln.strip() for ln in caption.splitlines() if ln.strip()), "")
            media_type = str(post.get("media_type") or "").upper()
            product_type = str(post.get("media_product_type") or "").upper()
            tag_prefix = "릴스" if product_type == "REELS" or media_type == "VIDEO" else "포스트"

            if username == "remini.friends":
                title_head = f"[레미니 인스타 · {tag_prefix}]"
            else:
                title_head = f"[인스타 · {tag_prefix}]"

            title = f"{title_head} {first_line[:70]}" if first_line else f"{title_head} @{username} 새 게시물"
            summary = caption[:160] if caption else f"@{username} {label} 공식 게시물"
            thumb = post.get("thumbnail_url") or (post.get("media_url") if media_type != "VIDEO" else None)

            ts_raw = str(post.get("timestamp") or "").strip()
            pub_dt = parse_iso_dt(ts_raw) or now_kst.astimezone(UTC)

            items.append(
                {
                    "id": f"ig_bd_{pid}",
                    "sourceChannel": "INSTAGRAM",
                    "category": "MEMBER" if detect_single_member(caption) else "NOTICE",
                    "trustBadge": "OFFICIAL",
                    "title": title,
                    "summary": summary,
                    "contentUrl": permalink,
                    "thumbnailUrl": thumb,
                    "publishedAt": iso_utc(pub_dt),
                    "isLive": False,
                    "memberTag": detect_single_member(caption),
                }
            )

    if items:
        print(f"[OK] Instagram Business Discovery collected {len(items)} official post(s)/reel(s).")
    return items


# ---------------------------------------------------------------------------
# 5D. Promote Verified Direct Official SNS Links from Schedules into Feed Tabs
# ---------------------------------------------------------------------------
def promote_social_schedule_links(
    schedules: list[dict[str, Any]],
    now_utc: datetime,
) -> list[dict[str, Any]]:
    promoted: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    recent_cutoff = now_utc - timedelta(days=45)

    for ev in schedules:
        url = str(ev.get("sourceUrl") or "").strip()
        if not url or not url.startswith("http") or url in seen_urls:
            continue
        lower_url = url.lower()

        if lower_url.rstrip("/") in (
            "https://artist.mnetplus.world/main/stg/rescene-official",
            "https://artist.mnetplus.world/main/stg/rescene-official/tag/notice",
            "https://www.instagram.com/rescene_official",
            "https://x.com/resceneofficial",
            "https://x.com/rescene_twt",
        ):
            continue

        channel: str | None = None
        category = "NOTICE"
        platform_label = ""
        if "mnetplus.world" in lower_url:
            channel = "MNET_PLUS"
            platform_label = "Mnet Plus 공식"
        elif "instagram.com/" in lower_url and any(seg in lower_url for seg in ("/p/", "/reel/", "/tv/", "/stories/")):
            channel = "INSTAGRAM"
            platform_label = "Instagram 공식"
        elif ("x.com/" in lower_url or "twitter.com/" in lower_url) and "/status/" in lower_url:
            member = detect_single_member(ev.get("title") or "")
            channel = "X_MEMBER" if ("rescene_twt" in lower_url or member is not None) else "X_OFFICIAL"
            category = "MEMBER" if channel == "X_MEMBER" else "NOTICE"
            platform_label = "X 멤버 소통" if channel == "X_MEMBER" else "X 공식 안내"
        if not channel:
            continue

        start_dt = parse_iso_dt(ev.get("startTime"))
        if start_dt and start_dt < recent_cutoff:
            continue

        seen_urls.add(url)
        pub_dt = start_dt if (start_dt and start_dt <= now_utc) else (now_utc - timedelta(minutes=len(promoted) * 15 + 5))
        title = str(ev.get("title") or "").strip()
        member_tag = detect_single_member(f"{title} {ev.get('description') or ''}")
        fid = hashlib.md5(f"social_{channel}_{url}".encode()).hexdigest()[:12]

        promoted.append(
            {
                "id": f"social_{fid}",
                "sourceChannel": channel,
                "category": category,
                "trustBadge": ev.get("trustBadge") or "OFFICIAL",
                "title": title,
                "summary": ev.get("description") or f"{platform_label} 원문 링크",
                "contentUrl": url,
                "thumbnailUrl": None,
                "publishedAt": iso_utc(pub_dt),
                "isLive": False,
                "memberTag": member_tag,
            }
        )

    if promoted:
        print(f"[OK] Promoted {len(promoted)} direct official Mnet Plus/X/Instagram link(s) to feed.")
    return promoted


# ---------------------------------------------------------------------------
# 6. Annual Anniversaries (Debut + 5 Member Birthdays)
# ---------------------------------------------------------------------------
def build_anniversaries(now_kst: datetime) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for year in (now_kst.year, now_kst.year + 1):
        anniv = year - 2024
        if anniv >= 1:
            items.append(
                {
                    "id": f"rescene_debut_{year}",
                    "title": f"RESCENE 데뷔 {anniv}주년 기념일",
                    "description": "2024년 3월 26일 싱글 1집 [Re:Scene] 데뷔 기념일",
                    "category": "ANNIVERSARY",
                    "trustBadge": "OFFICIAL",
                    "startTime": iso_utc(datetime(year, 3, 26, 0, 0, tzinfo=KST)),
                    "endTime": None,
                    "isAllDay": True,
                    "location": "REMINE & RESCENE",
                    "sourceUrl": "https://artist.mnetplus.world/main/stg/rescene-official",
                }
            )
        for m in MEMBERS:
            items.append(
                {
                    "id": f"rescene_bday_{m['code'].lower()}_{year}",
                    "title": f"RESCENE {m['ko']}({m['en']}) 생일",
                    "description": f"리센느 {m['ko']} 생일을 축하합니다",
                    "category": "ANNIVERSARY",
                    "trustBadge": "OFFICIAL",
                    "startTime": iso_utc(datetime(year, m["month"], m["day"], 0, 0, tzinfo=KST)),
                    "endTime": None,
                    "isAllDay": True,
                    "location": "RESCENE 공식 채널",
                    "sourceUrl": "https://artist.mnetplus.world/main/stg/rescene-official",
                }
            )
    return items


# ---------------------------------------------------------------------------
# 7. Merge & Deduplicate Across All Sources
# ---------------------------------------------------------------------------
def merge_schedules(
    curated: list[dict[str, Any]],
    blip: list[dict[str, Any]],
    reminder: list[dict[str, Any]],
    youtube: list[dict[str, Any]],
    news_extracted: list[dict[str, Any]],
    ai_extracted: list[dict[str, Any]],
    anniversaries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []

    def kst_date_str(ev: dict[str, Any]) -> str:
        dt = parse_iso_dt(ev.get("startTime"))
        return dt.astimezone(KST).strftime("%Y-%m-%d") if dt else ""

    def is_duplicate(cand: dict[str, Any], existing: dict[str, Any]) -> bool:
        if cand["id"] == existing["id"]:
            return True
        c_key = normalize_title_key(cand["title"])
        e_key = normalize_title_key(existing["title"])
        c_date = kst_date_str(cand)
        e_date = kst_date_str(existing)

        if ("팝업" in cand["title"] or "popup" in cand["title"].lower()) and (
            "팝업" in existing["title"] or "popup" in existing["title"].lower()
        ):
            c_end = parse_iso_dt(cand.get("endTime"))
            e_end = parse_iso_dt(existing.get("endTime"))
            if c_end and e_end and abs((c_end - e_end).days) <= 1:
                if ("성수" in f"{cand['title']} {cand.get('location') or ''}" and "성수" in f"{existing['title']} {existing.get('location') or ''}") or (
                    "향수" in cand["title"] and "향수" in existing["title"]
                ):
                    return True

        if cand["category"] == "ANNIVERSARY" and existing["category"] == "ANNIVERSARY" and c_date == e_date:
            if ("데뷔" in cand["title"] and "데뷔" in existing["title"]) or (c_key[:8] == e_key[:8]):
                return True

        if c_date == e_date and (c_key == e_key or (len(c_key) >= 6 and (c_key in e_key or e_key in c_key))):
            return True
        return False

    for group in (curated, anniversaries, blip, reminder, ai_extracted, news_extracted, youtube):
        for cand in group:
            matched_existing = next((ex for ex in merged if is_duplicate(cand, ex)), None)
            if matched_existing is not None:
                ex_url = str(matched_existing.get("sourceUrl") or "")
                cand_url = str(cand.get("sourceUrl") or "")
                if (not ex_url or "blip.kr" in ex_url or "reminder.io.kr" in ex_url) and cand_url and "blip.kr" not in cand_url and "reminder.io.kr" not in cand_url:
                    matched_existing["sourceUrl"] = cand_url
                if not matched_existing.get("endTime") and cand.get("endTime"):
                    matched_existing["endTime"] = cand["endTime"]
                if not matched_existing.get("location") and cand.get("location"):
                    matched_existing["location"] = cand["location"]
                continue
            merged.append(dict(cand))

    merged.sort(key=lambda x: x.get("startTime") or "")
    return merged


def merge_feeds(
    curated_feeds: list[dict[str, Any]],
    instagram_feeds: list[dict[str, Any]],
    social_promoted: list[dict[str, Any]],
    store_feeds: list[dict[str, Any]],
    youtube_feeds: list[dict[str, Any]],
    news_feeds: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    has_real_ig = len(instagram_feeds) > 0
    has_real_mnet = any(it.get("sourceChannel") == "MNET_PLUS" for it in social_promoted)
    has_real_x = any(it.get("sourceChannel") in ("X_OFFICIAL", "X_MEMBER") for it in social_promoted)

    for group in (instagram_feeds, social_promoted, store_feeds, youtube_feeds, news_feeds, curated_feeds):
        for item in group:
            fid = item["id"]
            if fid == "hub_instagram_official" and has_real_ig:
                continue
            if fid == "hub_mnet_notice" and has_real_mnet:
                continue
            if fid == "hub_x_official" and has_real_x:
                continue
            by_id.setdefault(fid, item)

    items = list(by_id.values())
    items.sort(key=lambda x: x.get("publishedAt") or "", reverse=True)
    return items[:120]


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect multi-source RESCENE Fan Hub static JSON bundle.")
    parser.add_argument("--curated", type=Path, default=Path("data/curated_events.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    now_utc = datetime.now(UTC)
    now_kst = now_utc.astimezone(KST)

    curated_events: list[dict[str, Any]] = []
    curated_feeds: list[dict[str, Any]] = []
    if args.curated.exists():
        raw_curated = json.loads(args.curated.read_text(encoding="utf-8"))
        curated_events = raw_curated.get("events", [])
        curated_feeds = raw_curated.get("feedItems", [])

    sources: list[str] = []

    yt_feeds, yt_schedules, live_banner = collect_youtube_rss()
    if yt_feeds:
        sources.append("YOUTUBE_RSS")

    ig_feeds = collect_instagram_business_discovery(now_kst)
    if ig_feeds:
        sources.append("INSTAGRAM_GRAPH_API")

    store_feeds = collect_official_store_products(now_kst)
    if store_feeds:
        sources.append("OFFICIAL_STORES")

    blip_schedules = collect_blip_schedules()
    if blip_schedules:
        sources.append("BLIP_SCHEDULE")

    reminder_schedules = collect_reminder_schedules(now_kst)
    if reminder_schedules:
        sources.append("OFFICIAL_CALENDAR")

    news_feeds, news_schedules = collect_google_news_rss(now_kst)
    if news_feeds:
        sources.append("GOOGLE_NEWS_RSS")

    ai_schedules = extract_events_with_gemini_helium(news_feeds, now_kst)
    if ai_schedules:
        sources.append("GEMINI_AI")

    if curated_events:
        sources.append("POPUP_CURATED")

    anniversaries = build_anniversaries(now_kst)

    all_schedules = merge_schedules(
        curated=curated_events,
        blip=blip_schedules,
        reminder=reminder_schedules,
        youtube=yt_schedules,
        news_extracted=news_schedules,
        ai_extracted=ai_schedules,
        anniversaries=anniversaries,
    )
    social_promoted = promote_social_schedule_links(all_schedules, now_utc)
    if social_promoted:
        sources.append("OFFICIAL_SNS_LINKS")

    all_feeds = merge_feeds(
        curated_feeds=curated_feeds,
        instagram_feeds=ig_feeds,
        social_promoted=social_promoted,
        store_feeds=store_feeds,
        youtube_feeds=yt_feeds,
        news_feeds=news_feeds,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    generated_at = iso_utc(now_utc)

    bundle = {
        "schemaVersion": 2,
        "generatedAt": generated_at,
        "sources": sources,
        "liveBanner": live_banner,
        "feedItems": all_feeds,
        "schedules": all_schedules,
    }
    (args.out_dir / "bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.out_dir / "feed.json").write_text(
        json.dumps(
            {
                "generatedAt": generated_at,
                "sources": sources,
                "liveBanner": live_banner,
                "items": all_feeds,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (args.out_dir / "schedules.json").write_text(
        json.dumps(
            {
                "generatedAt": generated_at,
                "sources": sources,
                "events": all_schedules,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        f"[OK] Generated RESCENE bundle: {len(all_feeds)} feed items, "
        f"{len(all_schedules)} schedules from {sources}"
    )


if __name__ == "__main__":
    main()
