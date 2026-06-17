"""Hacker News search via Algolia API (free, no auth required)."""

import html
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import http_util
from .relevance import extract_core_subject, token_overlap_relevance

ALGOLIA_SEARCH = "https://hn.algolia.com/api/v1/search"
ALGOLIA_ITEMS = "https://hn.algolia.com/api/v1/items"

DEPTH_CONFIG = {"quick": 15, "default": 30, "deep": 60}
ENRICH_LIMITS = {"quick": 3, "default": 5, "deep": 10}

# Minimum HN points for a story to be included (applied client-side; see note in
# search_hackernews for why this isn't part of the Algolia numericFilters query).
MIN_POINTS = 2


def _log(msg: str):
    sys.stderr.write(f"[HN] {msg}\n")
    sys.stderr.flush()


def _date_to_unix(date_str: str) -> int:
    parts = date_str.split("-")
    dt = datetime(int(parts[0]), int(parts[1]), int(parts[2]), tzinfo=timezone.utc)
    return int(dt.timestamp())


def _unix_to_date(ts: int) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d")


def _strip_html(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<p>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()


def _fetch_comments(object_id: str, max_comments: int = 5) -> List[Dict]:
    """Fetch top-level comments for a story."""
    try:
        data = http_util.get(f"{ALGOLIA_ITEMS}/{object_id}", timeout=15)
    except Exception as e:
        _log(f"Comment fetch failed for {object_id}: {e}")
        return []

    children = data.get("children", [])
    real = [c for c in children if c.get("text") and c.get("author")]
    real.sort(key=lambda c: c.get("points") or 0, reverse=True)

    comments = []
    for c in real[:max_comments]:
        text = _strip_html(c.get("text", ""))
        comments.append({
            "author": c.get("author", ""),
            "text": text[:300] + ("..." if len(text) > 300 else ""),
            "points": c.get("points") or 0,
        })
    return comments


def search_hackernews(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
) -> List[Dict[str, Any]]:
    """Search Hacker News and return normalized results with comments.

    Args:
        topic: Search topic
        from_date: Start date YYYY-MM-DD
        to_date: End date YYYY-MM-DD
        depth: quick, default, or deep

    Returns:
        List of normalized item dicts
    """
    count = DEPTH_CONFIG.get(depth, DEPTH_CONFIG["default"])
    from_ts = _date_to_unix(from_date)
    to_ts = _date_to_unix(to_date) + 86400

    core = extract_core_subject(topic)
    _log(f"Searching for '{core}' (depth={depth}, count={count})")

    from urllib.parse import urlencode
    # NOTE: Only `created_at_i` is reliably filterable on the HN Algolia index.
    # Including `points` in numericFilters triggers an "invalid numeric attribute"
    # error (HTTP 400) because it isn't in the index's numericAttributesForFiltering.
    # We keep just the date bounds here and apply the points threshold client-side.
    # Over-fetch a bit so the client-side points filter still leaves enough results.
    params = urlencode({
        "query": core,
        "tags": "story",
        "numericFilters": f"created_at_i>{from_ts},created_at_i<{to_ts}",
        "hitsPerPage": str(min(count * 2, 100)),
    })

    try:
        response = http_util.get(f"{ALGOLIA_SEARCH}?{params}", timeout=30)
    except Exception as e:
        _log(f"Search failed: {e}")
        return []

    hits = response.get("hits", [])
    # Apply the points threshold here instead of in numericFilters.
    hits = [h for h in hits if (h.get("points") or 0) > MIN_POINTS][:count]
    _log(f"Found {len(hits)} stories")

    # Normalize
    items = []
    for i, hit in enumerate(hits):
        object_id = hit.get("objectID", "")
        points = hit.get("points") or 0
        num_comments = hit.get("num_comments") or 0
        created_at_i = hit.get("created_at_i")
        date_str = _unix_to_date(created_at_i) if created_at_i else None

        hn_url = f"https://news.ycombinator.com/item?id={object_id}"
        article_url = hit.get("url") or ""

        # Relevance scoring
        rank_score = max(0.3, 1.0 - (i * 0.02))
        engagement_boost = min(0.2, math.log1p(points) / 40)
        content_score = token_overlap_relevance(core, hit.get("title", ""))
        relevance = min(1.0, 0.6 * rank_score + 0.4 * content_score + engagement_boost)

        items.append({
            "id": f"H{i + 1}",
            "source": "hackernews",
            "object_id": object_id,
            "title": hit.get("title", ""),
            "url": article_url,
            "hn_url": hn_url,
            "author": hit.get("author", ""),
            "date": date_str,
            "score": points,
            "num_comments": num_comments,
            "relevance": round(relevance, 2),
        })

    # Enrich top stories with comments
    enrich_limit = ENRICH_LIMITS.get(depth, ENRICH_LIMITS["default"])
    by_points = sorted(range(len(items)), key=lambda i: items[i].get("score", 0), reverse=True)
    to_enrich = by_points[:enrich_limit]

    _log(f"Enriching top {len(to_enrich)} stories with comments")

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(_fetch_comments, items[idx]["object_id"]): idx
            for idx in to_enrich
        }
        for future in as_completed(futures):
            idx = futures[future]
            try:
                items[idx]["top_comments"] = future.result(timeout=15)
            except Exception:
                items[idx]["top_comments"] = []

    _log(f"Final: {len(items)} HN stories")
    return items
