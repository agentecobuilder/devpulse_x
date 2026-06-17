"""Reddit search: ScrapeCreators API with free JSON fallback.

ScrapeCreators: richer data, engagement metrics, comment trees.
Free fallback: Reddit's public .json endpoints (rate-limited but no key needed).
"""

import base64
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, quote

from . import http_util
from .relevance import extract_core_subject, token_overlap_relevance

SCRAPECREATORS_BASE = "https://api.scrapecreators.com/v1/reddit"

# Reddit OAuth endpoints. As of mid-2026 Reddit blocks unauthenticated public
# .json access (HTTP 403 "Blocked"), so authenticated OAuth is the supported
# free path. A free "script" app (https://www.reddit.com/prefs/apps) provides
# the client id/secret used for the app-only client_credentials flow below.
REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_OAUTH_BASE = "https://oauth.reddit.com"

DEPTH_CONFIG = {
    "quick": {"global_searches": 1, "subreddit_searches": 2, "comment_enrichments": 3, "timeframe": "week"},
    "default": {"global_searches": 2, "subreddit_searches": 3, "comment_enrichments": 5, "timeframe": "month"},
    "deep": {"global_searches": 3, "subreddit_searches": 5, "comment_enrichments": 8, "timeframe": "month"},
}

# Subreddits relevant to AI/ML/eval that we always check
AI_SUBREDDITS = [
    "MachineLearning", "LocalLLaMA", "artificial", "LangChain",
    "ChatGPT", "ClaudeAI", "OpenAI",
]


def _log(msg: str):
    sys.stderr.write(f"[Reddit] {msg}\n")
    sys.stderr.flush()


def _sc_headers(token: str) -> Dict[str, str]:
    return {"x-api-key": token, "Content-Type": "application/json"}


def _parse_date(created_utc) -> Optional[str]:
    if not created_utc:
        return None
    try:
        dt = datetime.fromtimestamp(float(created_utc), tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    except (ValueError, TypeError, OSError):
        return None


def _normalize_post(post: Dict, idx: int, source: str, query: str = "") -> Dict[str, Any]:
    """Normalize a Reddit post to standard format."""
    permalink = post.get("permalink", "")
    url = f"https://www.reddit.com{permalink}" if permalink else post.get("url", "")
    if url and "reddit.com" not in url:
        url = ""

    title = str(post.get("title", "")).strip()
    selftext = str(post.get("selftext", ""))

    # Relevance scoring: title-weighted
    if query:
        title_score = token_overlap_relevance(query, title)
        if selftext.strip():
            body_score = token_overlap_relevance(query, selftext)
            relevance = round(0.75 * title_score + 0.25 * max(title_score, body_score), 2)
        else:
            relevance = title_score
    else:
        relevance = 0.7

    return {
        "id": f"R{idx}",
        "source": "reddit",
        "reddit_id": post.get("id", ""),
        "title": title,
        "url": url,
        "subreddit": str(post.get("subreddit", "")).strip(),
        "date": _parse_date(post.get("created_utc")),
        "score": post.get("ups") or post.get("score", 0),
        "num_comments": post.get("num_comments", 0),
        "relevance": relevance,
        "source_label": source,
        "selftext": selftext[:500],
    }


# ---- ScrapeCreators backend ----

def _sc_global_search(query: str, token: str, sort: str = "relevance", timeframe: str = "month") -> List[Dict]:
    try:
        params = urlencode({"query": query, "sort": sort, "timeframe": timeframe})
        url = f"{SCRAPECREATORS_BASE}/search?{params}"
        data = http_util.get(url, headers=_sc_headers(token))
        return data.get("posts", data.get("data", []))
    except Exception as e:
        _log(f"SC global search error: {e}")
        return []


def _sc_subreddit_search(subreddit: str, query: str, token: str, timeframe: str = "month") -> List[Dict]:
    try:
        params = urlencode({"subreddit": subreddit, "query": query, "sort": "relevance", "timeframe": timeframe})
        url = f"{SCRAPECREATORS_BASE}/subreddit/search?{params}"
        data = http_util.get(url, headers=_sc_headers(token))
        return data.get("posts", data.get("data", []))
    except Exception as e:
        _log(f"SC subreddit search error for r/{subreddit}: {e}")
        return []


def _sc_fetch_comments(post_url: str, token: str) -> List[Dict]:
    try:
        params = urlencode({"url": post_url})
        url = f"{SCRAPECREATORS_BASE}/post/comments?{params}"
        data = http_util.get(url, headers=_sc_headers(token))
        return data.get("comments", data.get("data", []))
    except Exception as e:
        _log(f"SC comment fetch error: {e}")
        return []


# ---- Reddit OAuth backend (authenticated, free) ----

# Cache the app-only token for the lifetime of the process.
_oauth_token_cache: Dict[str, Any] = {"token": None, "expires_at": 0.0}


def _get_oauth_token(client_id: str, client_secret: str) -> Optional[str]:
    """Fetch (and cache) an app-only OAuth token via the client_credentials grant."""
    now = time.time()
    if _oauth_token_cache["token"] and now < _oauth_token_cache["expires_at"]:
        return _oauth_token_cache["token"]

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    headers = {
        "Authorization": f"Basic {basic}",
        "User-Agent": http_util.USER_AGENT,
    }
    try:
        data = http_util.post(
            REDDIT_TOKEN_URL,
            headers=headers,
            form_data={"grant_type": "client_credentials"},
            timeout=15,
        )
    except Exception as e:
        _log(f"OAuth token request failed: {e}")
        return None

    token = data.get("access_token")
    if not token:
        _log(f"OAuth token response missing access_token: {data}")
        return None

    expires_in = data.get("expires_in", 3600)
    _oauth_token_cache["token"] = token
    # Refresh a minute early to avoid edge-of-expiry failures.
    _oauth_token_cache["expires_at"] = now + float(expires_in) - 60
    return token


def _oauth_headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"bearer {token}", "User-Agent": http_util.USER_AGENT}


def _oauth_search(query: str, token: str, subreddit: str = "", timeframe: str = "month", limit: int = 25) -> List[Dict]:
    """Search Reddit via the authenticated OAuth API (oauth.reddit.com)."""
    try:
        t_map = {"week": "week", "month": "month", "year": "year"}
        t = t_map.get(timeframe, "month")

        if subreddit:
            base = f"{REDDIT_OAUTH_BASE}/r/{subreddit}/search"
            params = urlencode({"q": query, "sort": "relevance", "t": t, "limit": limit, "restrict_sr": "on", "raw_json": 1})
        else:
            base = f"{REDDIT_OAUTH_BASE}/search"
            params = urlencode({"q": query, "sort": "relevance", "t": t, "limit": limit, "raw_json": 1})

        url = f"{base}?{params}"
        data = http_util.get(url, headers=_oauth_headers(token), timeout=15)

        posts = []
        for child in data.get("data", {}).get("children", []):
            posts.append(child.get("data", {}))
        return posts
    except Exception as e:
        _log(f"OAuth search error: {e}")
        return []


def _oauth_fetch_comments(permalink: str, token: str, limit: int = 10) -> List[Dict]:
    """Fetch comments for a post via the authenticated OAuth API."""
    try:
        path = permalink.rstrip("/")
        url = f"{REDDIT_OAUTH_BASE}{path}?raw_json=1&limit={limit}"
        data = http_util.get(url, headers=_oauth_headers(token), timeout=15)

        if isinstance(data, list) and len(data) > 1:
            comments = []
            for c in data[1].get("data", {}).get("children", []):
                cdata = c.get("data", {})
                if cdata.get("body") and cdata.get("author") not in ("[deleted]", "AutoModerator"):
                    comments.append(cdata)
            return comments
        return []
    except Exception as e:
        _log(f"OAuth comment fetch error: {e}")
        return []


# ---- Free Reddit JSON fallback ----

def _free_search(query: str, subreddit: str = "", timeframe: str = "month", limit: int = 25) -> List[Dict]:
    """Search Reddit via public .json endpoints (no auth needed)."""
    try:
        t_map = {"week": "week", "month": "month", "year": "year"}
        t = t_map.get(timeframe, "month")

        if subreddit:
            base = f"https://www.reddit.com/r/{subreddit}/search.json"
            params = urlencode({"q": query, "sort": "relevance", "t": t, "limit": limit, "restrict_sr": "on", "raw_json": 1})
        else:
            base = "https://www.reddit.com/search.json"
            params = urlencode({"q": query, "sort": "relevance", "t": t, "limit": limit, "raw_json": 1})

        url = f"{base}?{params}"
        headers = {"User-Agent": http_util.USER_AGENT}
        data = http_util.get(url, headers=headers, timeout=15)

        posts = []
        children = data.get("data", {}).get("children", [])
        for child in children:
            posts.append(child.get("data", {}))
        return posts
    except Exception as e:
        _log(f"Free Reddit search error: {e}")
        return []


def _free_fetch_comments(permalink: str, limit: int = 10) -> List[Dict]:
    """Fetch comments via public Reddit JSON."""
    try:
        path = permalink.rstrip("/")
        if not path.endswith(".json"):
            path += ".json"
        url = f"https://www.reddit.com{path}?raw_json=1&limit={limit}"
        headers = {"User-Agent": http_util.USER_AGENT}
        data = http_util.get(url, headers=headers, timeout=15)

        if isinstance(data, list) and len(data) > 1:
            comments_data = data[1].get("data", {}).get("children", [])
            comments = []
            for c in comments_data:
                cdata = c.get("data", {})
                if cdata.get("body") and cdata.get("author") not in ("[deleted]", "AutoModerator"):
                    comments.append(cdata)
            return comments
        return []
    except Exception as e:
        _log(f"Free comment fetch error: {e}")
        return []


# ---- Subreddit discovery ----

def discover_subreddits(results: List[Dict], topic: str = "", max_subs: int = 5) -> List[str]:
    """Find most relevant subreddits from search results."""
    core = extract_core_subject(topic) if topic else ""
    core_words = set(core.lower().split()) if core else set()

    scores: Counter = Counter()
    for post in results:
        sub = post.get("subreddit", "")
        if not sub:
            continue
        base = 1.0
        sub_lower = sub.lower()
        if core_words and any(w in sub_lower for w in core_words if len(w) > 2):
            base += 2.0
        ups = post.get("ups") or post.get("score", 0)
        if ups and ups > 100:
            base += 0.5
        scores[sub] += base

    return [sub for sub, _ in scores.most_common(max_subs)]


# ---- Dedup ----

def _dedupe(posts: List[Dict]) -> List[Dict]:
    seen_ids, seen_urls = set(), set()
    unique = []
    for post in posts:
        rid = post.get("reddit_id", "")
        url = post.get("url", "")
        if rid and rid in seen_ids:
            continue
        if url and url in seen_urls:
            continue
        if rid:
            seen_ids.add(rid)
        if url:
            seen_urls.add(url)
        unique.append(post)
    return unique


# ---- Main entry point ----

def search_reddit(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    sc_token: str = None,
    reddit_client_id: str = None,
    reddit_client_secret: str = None,
) -> List[Dict[str, Any]]:
    """Full Reddit search pipeline.

    Backend priority:
      1. ScrapeCreators (if sc_token) - richest data.
      2. Reddit OAuth (if client id + secret) - free, authenticated.
      3. Free public .json - legacy; blocked by Reddit (HTTP 403) as of mid-2026.

    Args:
        topic: Search topic
        from_date: Start date YYYY-MM-DD
        to_date: End date YYYY-MM-DD
        depth: quick, default, or deep
        sc_token: ScrapeCreators API key (optional)
        reddit_client_id: Reddit app client id (optional)
        reddit_client_secret: Reddit app client secret (optional)

    Returns:
        List of normalized post dicts
    """
    config = DEPTH_CONFIG.get(depth, DEPTH_CONFIG["default"])
    timeframe = config["timeframe"]
    core = extract_core_subject(topic)

    # Decide backend.
    oauth_token = None
    if sc_token:
        backend = "scrapecreators"
    elif reddit_client_id and reddit_client_secret:
        oauth_token = _get_oauth_token(reddit_client_id, reddit_client_secret)
        backend = "oauth" if oauth_token else "free"
        if backend == "free":
            _log("OAuth credentials present but token fetch failed; falling back to free JSON")
    else:
        backend = "free"

    use_sc = backend == "scrapecreators"
    use_oauth = backend == "oauth"

    backend_label = {
        "scrapecreators": "ScrapeCreators",
        "oauth": "OAuth (authenticated)",
        "free": "free JSON",
    }[backend]
    _log(f"Searching for '{core}' (depth={depth}, backend={backend_label})")
    if backend == "free":
        _log("WARNING: Reddit blocks unauthenticated .json (HTTP 403) as of mid-2026. "
             "Set REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET (free script app) or "
             "SCRAPECREATORS_API_KEY to get Reddit results.")

    # Phase 1: Global search
    all_raw = []
    queries = [core]
    if core.lower() != topic.lower().strip().rstrip("?!."):
        clean = topic.strip().rstrip("?!.")
        if len(clean.split()) <= 8:
            queries.append(clean)

    max_global = config["global_searches"]
    for i, q in enumerate(queries[:max_global]):
        if use_sc:
            sort = "relevance" if i == 0 else "top"
            posts = _sc_global_search(q, sc_token, sort=sort, timeframe=timeframe)
        elif use_oauth:
            posts = _oauth_search(q, oauth_token, timeframe=timeframe)
            time.sleep(0.5)
        else:
            posts = _free_search(q, timeframe=timeframe)
            time.sleep(1)  # Rate limit courtesy
        _log(f"  Global '{q}': {len(posts)} results")
        all_raw.extend(posts)

    # Phase 2: Normalize
    items = []
    for i, post in enumerate(all_raw):
        items.append(_normalize_post(post, i + 1, "global", query=core))

    # Phase 3: Discover + targeted subreddit searches
    discovered = discover_subreddits(all_raw, topic=topic, max_subs=config["subreddit_searches"])
    _log(f"  Discovered subreddits: {discovered}")

    for sub in discovered[:config["subreddit_searches"]]:
        if use_sc:
            sub_posts = _sc_subreddit_search(sub, core, sc_token, timeframe=timeframe)
        elif use_oauth:
            sub_posts = _oauth_search(core, oauth_token, subreddit=sub, timeframe=timeframe)
            time.sleep(0.5)
        else:
            sub_posts = _free_search(core, subreddit=sub, timeframe=timeframe)
            time.sleep(1)
        _log(f"  r/{sub}: {len(sub_posts)} results")
        for j, post in enumerate(sub_posts):
            items.append(_normalize_post(post, len(items) + j + 1, f"r/{sub}", query=core))

    # Phase 4: Deduplicate
    items = _dedupe(items)

    # Phase 5: Date filter
    in_range = []
    for item in items:
        if item["date"] and from_date <= item["date"] <= to_date:
            in_range.append(item)
        elif item["date"] is None:
            in_range.append(item)

    if in_range:
        items = in_range

    # Phase 6: Sort by engagement
    items.sort(key=lambda x: x.get("score", 0), reverse=True)

    # Re-index
    for i, item in enumerate(items):
        item["id"] = f"R{i + 1}"

    # Phase 7: Comment enrichment (top posts only)
    max_comments = config["comment_enrichments"]
    for item in items[:max_comments]:
        url = item.get("url", "")
        if not url:
            continue

        if use_sc:
            raw_comments = _sc_fetch_comments(url, sc_token)
        elif use_oauth:
            permalink = url.replace("https://www.reddit.com", "")
            raw_comments = _oauth_fetch_comments(permalink, oauth_token)
            time.sleep(0.5)
        else:
            permalink = url.replace("https://www.reddit.com", "")
            raw_comments = _free_fetch_comments(permalink)
            time.sleep(0.5)

        top_comments = []
        for c in raw_comments[:5]:
            body = c.get("body", "")
            if not body or body in ("[deleted]", "[removed]"):
                continue
            top_comments.append({
                "author": c.get("author", ""),
                "score": c.get("ups") or c.get("score", 0),
                "excerpt": body[:300],
            })

        top_comments.sort(key=lambda c: c.get("score", 0), reverse=True)
        item["top_comments"] = top_comments

    _log(f"  Final: {len(items)} Reddit posts")
    return items
