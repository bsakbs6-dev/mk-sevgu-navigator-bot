from __future__ import annotations

import asyncio
import html as htmllib
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime

VK_GROUP_URL = "https://vk.com/sev_mk"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
CACHE_TTL_SECONDS = 300

SCHEDULE_KEYWORDS = (
    "расписан",
    "замен",
    "изменен",
    "сесси",
    "экзамен",
    "зачет",
    "зачёт",
    "график",
)


@dataclass
class VkPost:
    post_id: int
    owner_id: int
    date_str: str
    text: str
    photos: list[str]
    url: str


_cache_posts: list[VkPost] = []
_cache_ts: float = 0.0


def _fetch_posts_sync(limit: int = 10) -> list[VkPost]:
    req = urllib.request.Request(VK_GROUP_URL, headers={"User-Agent": USER_AGENT})
    raw = urllib.request.urlopen(req, timeout=12).read()
    text = raw.decode("cp1251", "ignore")

    m = re.search(r'"items"\s*:\s*(\[\s*\{\s*"inner_type"\s*:\s*"wall_wallpost".*)', text)
    if not m:
        return []

    dec = json.JSONDecoder()
    items, _ = dec.raw_decode(m.group(1))

    result: list[VkPost] = []
    for p in items[:limit]:
        post_id = int(p.get("id", 0))
        owner_id = int(p.get("owner_id", -105538113))
        ts = int(p.get("date", 0))
        date_str = datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M") if ts else ""
        post_text = htmllib.unescape(p.get("text", "")).strip()

        photos: list[str] = []
        for att in p.get("attachments", []):
            if att.get("type") == "photo":
                sizes = att.get("photo", {}).get("sizes", [])
                if sizes:
                    best = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0))
                    url = best.get("url", "")
                    if url:
                        photos.append(url)

        result.append(
            VkPost(
                post_id=post_id,
                owner_id=owner_id,
                date_str=date_str,
                text=post_text,
                photos=photos,
                url=f"https://vk.com/wall{owner_id}_{post_id}",
            )
        )
    return result


async def get_vk_posts(force_refresh: bool = False) -> list[VkPost]:
    global _cache_posts, _cache_ts
    now = time.time()
    if not force_refresh and _cache_posts and (now - _cache_ts) < CACHE_TTL_SECONDS:
        return _cache_posts

    posts = await asyncio.to_thread(_fetch_posts_sync, 10)
    if posts:
        _cache_posts = posts
        _cache_ts = now
    return _cache_posts


async def get_latest_schedule_post(force_refresh: bool = False) -> VkPost | None:
    posts = await get_vk_posts(force_refresh=force_refresh)
    for post in posts:
        low = post.text.lower()
        if any(kw in low for kw in SCHEDULE_KEYWORDS) and post.photos:
            return post
    for post in posts:
        if any(kw in post.text.lower() for kw in SCHEDULE_KEYWORDS):
            return post
    return posts[0] if posts else None


def download_image_sync(url: str, dest_path: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    data = urllib.request.urlopen(req, timeout=15).read()
    with open(dest_path, "wb") as f:
        f.write(data)
    return dest_path
