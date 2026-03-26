"""GitHub Discussions + Issues search via GitHub REST API (free, no auth required for public repos).

Searches GitHub for discussions, issues, and repos related to a topic.
Uses the GitHub Search API which has a 10 req/min rate limit for unauthenticated requests.
"""

import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, quote

from . import http_util
from .relevance import extract_core_subject, token_overlap_relevance

GITHUB_SEARCH_API = "https://api.github.com/search"

DEPTH_CONFIG = {
    "quick": {"issues": 15, "repos": 5},
    "default": {"issues": 30, "repos": 10},
    "deep": {"issues": 50, "repos": 15},
}


def _log(msg: str):
    sys.stderr.write(f"[GitHub] {msg}\n")
    sys.stderr.flush()


def _github_headers(token: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": http_util.USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"token {token}"
    return headers


def _parse_date(date_str: Optional[str]) -> Optional[str]:
    """Parse ISO 8601 date to YYYY-MM-DD."""
    if not date_str:
        return None
    try:
        return date_str[:10]
    except (ValueError, IndexError):
        return None


def search_issues_and_discussions(
    topic: str,
    from_date: str,
    to_date: str,
    depth: str = "default",
    gh_token: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Search GitHub issues and discussions.

    GitHub's search API covers issues, PRs, and discussions (via issues search).
    Discussions are indexed as issues with the "discussion" label in many repos,
    but we also search for them via the general text search.

    Args:
        topic: Search topic
        from_date: Start date YYYY-MM-DD
        to_date: End date YYYY-MM-DD
        depth: quick, default, or deep
        gh_token: Optional GitHub personal access token (higher rate limits)

    Returns:
        List of normalized item dicts
    """
    config = DEPTH_CONFIG.get(depth, DEPTH_CONFIG["default"])
    core = extract_core_subject(topic)
    headers = _github_headers(gh_token)

    _log(f"Searching for '{core}' (depth={depth})")

    items = []

    # Search 1: Issues and discussions
    try:
        # GitHub search query: topic + date range + sort by reactions
        q = f"{core} created:{from_date}..{to_date}"
        params = urlencode({
            "q": q,
            "sort": "reactions",
            "order": "desc",
            "per_page": str(config["issues"]),
        })
        url = f"{GITHUB_SEARCH_API}/issues?{params}"
        data = http_util.get(url, headers=headers, timeout=30)

        for i, item in enumerate(data.get("items", [])):
            title = item.get("title", "")
            body = str(item.get("body", "") or "")[:500]
            html_url = item.get("html_url", "")

            # Determine type
            is_pr = "/pull/" in html_url
            item_type = "pr" if is_pr else "issue"
            if item.get("pull_request"):
                item_type = "pr"

            # Get repo name from URL
            repo = ""
            if html_url:
                parts = html_url.replace("https://github.com/", "").split("/")
                if len(parts) >= 2:
                    repo = f"{parts[0]}/{parts[1]}"

            # Reactions as engagement signal
            reactions = item.get("reactions", {})
            total_reactions = sum([
                reactions.get("+1", 0),
                reactions.get("-1", 0),
                reactions.get("laugh", 0),
                reactions.get("hooray", 0),
                reactions.get("heart", 0),
                reactions.get("rocket", 0),
                reactions.get("eyes", 0),
            ])

            relevance = token_overlap_relevance(core, f"{title} {body[:200]}")

            items.append({
                "id": f"G{len(items) + 1}",
                "source": "github",
                "type": item_type,
                "title": title,
                "url": html_url,
                "repo": repo,
                "author": item.get("user", {}).get("login", ""),
                "date": _parse_date(item.get("created_at")),
                "score": total_reactions,
                "num_comments": item.get("comments", 0),
                "state": item.get("state", ""),
                "labels": [l.get("name", "") for l in item.get("labels", [])],
                "relevance": round(relevance, 2),
                "body_preview": body[:300],
            })

        _log(f"  Issues/discussions: {len(items)} results")

    except http_util.HTTPError as e:
        if e.status_code == 403:
            _log(f"  Rate limited on issues search. Consider providing a GitHub token.")
        else:
            _log(f"  Issues search error: {e}")
    except Exception as e:
        _log(f"  Issues search error: {e}")

    time.sleep(2)  # Rate limit courtesy between searches

    # Search 2: Repository search (finds trending repos on the topic)
    try:
        q = f"{core} created:>{from_date}"
        params = urlencode({
            "q": q,
            "sort": "stars",
            "order": "desc",
            "per_page": str(config["repos"]),
        })
        url = f"{GITHUB_SEARCH_API}/repositories?{params}"
        data = http_util.get(url, headers=headers, timeout=30)

        repo_items = []
        for item in data.get("items", []):
            name = item.get("full_name", "")
            description = str(item.get("description", "") or "")
            html_url = item.get("html_url", "")

            relevance = token_overlap_relevance(core, f"{name} {description}")

            repo_items.append({
                "id": f"G{len(items) + len(repo_items) + 1}",
                "source": "github",
                "type": "repo",
                "title": f"[Repo] {name}",
                "url": html_url,
                "repo": name,
                "author": item.get("owner", {}).get("login", ""),
                "date": _parse_date(item.get("created_at")),
                "score": item.get("stargazers_count", 0),
                "num_comments": item.get("open_issues_count", 0),
                "state": "active",
                "labels": [item.get("language", "")] if item.get("language") else [],
                "relevance": round(relevance, 2),
                "body_preview": description[:300],
                "stars": item.get("stargazers_count", 0),
                "forks": item.get("forks_count", 0),
            })

        items.extend(repo_items)
        _log(f"  Repos: {len(repo_items)} results")

    except http_util.HTTPError as e:
        if e.status_code == 403:
            _log(f"  Rate limited on repo search.")
        else:
            _log(f"  Repo search error: {e}")
    except Exception as e:
        _log(f"  Repo search error: {e}")

    # Sort by engagement (reactions/stars)
    items.sort(key=lambda x: x.get("score", 0), reverse=True)

    # Re-index
    for i, item in enumerate(items):
        item["id"] = f"G{i + 1}"

    _log(f"  Final: {len(items)} GitHub results")
    return items
