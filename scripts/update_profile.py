#!/usr/bin/env python3
"""Refresh verified external merged PRs and a dark GitHub stats card.

Runs in the 0PeterAdel/0PeterAdel profile repository via GitHub Actions.
Only the marked README sections are touched. No third-party dependencies.
"""
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import json
import os
import re

USERNAME = "0PeterAdel"
# Personal repositories and the author's own Shift-Core organization are not
# external open-source contributions.
EXCLUDED_OWNERS = {USERNAME.casefold(), "shift-core"}
README = Path("README.md")
STATS_PATH = Path("assets/github-stats-dark.svg")
START = "<!-- OPEN SOURCE CONTRIBUTIONS START -->"
END = "<!-- OPEN SOURCE CONTRIBUTIONS END -->"
TOKEN = os.environ.get("GH_TOKEN")
LABELS = {
    "CrossGL/crosstl": "CrossTL",
    "alltheplaces/alltheplaces": "AllThePlaces",
    "huggingface/huggingface_hub": "Hugging Face Hub",
    "mozilla-ai/any-llm": "Mozilla AI · any-llm",
}
HIGHLIGHTS = {
    "mozilla-ai/any-llm": "Enabled streaming for supported structured outputs in the Groq provider.",
    "huggingface/huggingface_hub": "Corrected the get_discussion_details example in the community guide.",
}

def github_json(url, payload=None):
    if not TOKEN:
        raise RuntimeError("GH_TOKEN is required")
    request = Request(
        url, data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "0PeterAdel-profile-updater",
        },
    )
    with urlopen(request, timeout=40) as response:
        result = json.load(response)
    if isinstance(result, dict) and result.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {result['errors']}")
    return result


def verified_merged_prs():
    search = f"is:pr is:merged is:public author:{USERNAME} -user:{USERNAME} -org:Shift-Core"
    results = []
    for page in range(1, 11):
        params = urlencode({"q": search, "sort": "updated", "order": "desc", "per_page": 100, "page": page})
        page_data = github_json(f"https://api.github.com/search/issues?{params}")
        if page_data.get("incomplete_results") or page_data.get("total_count", 0) > 1000:
            raise RuntimeError("Incomplete or oversized search; preserving existing README")
        items = page_data["items"]
        if page == 1 and not items:
            raise RuntimeError("Search returned zero merged PRs; preserving existing README")
        for issue in items:
            match = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", issue["html_url"])
            if not match:
                continue
            owner, repo, number = match.groups()
            if owner.casefold() in EXCLUDED_OWNERS:
                continue
            # Verify each result as merged by this author, not merely closed.
            pr = github_json(f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}")
            if not pr.get("merged_at") or pr.get("user", {}).get("login", "").casefold() != USERNAME.casefold():
                continue
            results.append({
                "repo": f"{owner}/{repo}",
                "number": int(number),
                "title": pr["title"],
                "url": pr["html_url"],
                "merged": pr["merged_at"],
            })
        if len(items) < 100:
            break
    if not results:
        raise RuntimeError("No verified external merged PRs; refusing to erase contributions")
    return results



def verified_open_prs():
    """Discover the author's open PRs in external repos, without counting them as merged."""
    search = f"is:pr is:open is:public author:{USERNAME} -user:{USERNAME} -org:Shift-Core"
    results = []
    seen = set()
    for page in range(1, 11):
        params = urlencode({"q": search, "sort": "updated", "order": "desc", "per_page": 100, "page": page})
        page_data = github_json(f"https://api.github.com/search/issues?{params}")
        if page_data.get("incomplete_results"):
            raise RuntimeError("GitHub search results are incomplete; retaining the current README")
        if page_data.get("incomplete_results") or page_data.get("total_count", 0) > 1000:
            raise RuntimeError("Incomplete or oversized search; preserving existing README")
        items = page_data["items"]
        for issue in items:
            match = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)", issue["html_url"])
            if not match:
                continue
            owner, repo, number = match.groups()
            key = (owner.casefold(), repo.casefold(), int(number))
            if owner.casefold() in EXCLUDED_OWNERS or key in seen:
                continue
            pr = github_json(f"https://api.github.com/repos/{owner}/{repo}/pulls/{number}")
            if (
                pr.get("state") != "open"
                or pr.get("merged_at")
                or pr.get("user", {}).get("login", "").casefold() != USERNAME.casefold()
            ):
                continue
            seen.add(key)
            results.append({
                "repo": f"{owner}/{repo}",
                "number": int(number),
                "title": pr["title"],
                "url": pr["html_url"],
                "updated": pr["updated_at"],
            })
        if len(items) < 100:
            break
    return sorted(results, key=lambda p: p["updated"], reverse=True)


def render_open_prs(prs):
    """Keep work in review clearly separate from accepted merged contributions."""
    if not prs:
        return ""
    entries = [
        f'<li><a href="{escape(pr["url"], quote=True)}">'
        f'{escape(pr["repo"])} #{pr["number"]}</a> — {escape(pr["title"][:110])}</li>'
        for pr in prs[:12]
    ]
    lines = [
        f'<details><summary>⏳ Open external pull requests ({len(prs)})</summary>',
        '<ul>',
        *entries,
        '</ul>',
        '<p align="center"><a href="https://github.com/pulls?q=is%3Apr%20is%3Aopen%20author%3A0PeterAdel">View all open PRs</a></p>',
        '</details>',
    ]
    return "\n".join(lines) + "\n"


def render_contributions(prs, open_prs):
    grouped = defaultdict(list)
    for pr in prs:
        grouped[pr["repo"]].append(pr)
    highlight_order = list(HIGHLIGHTS.keys())
    repos = sorted(
        grouped,
        key=lambda r: (
            0 if r in HIGHLIGHTS else 1,
            highlight_order.index(r) if r in HIGHLIGHTS else 999,
            "" if r in HIGHLIGHTS else r.casefold(),
        ),
    )
    # Sort non-highlight repos by latest merge date descending while keeping highlights first
    highlight_repos = [r for r in repos if r in HIGHLIGHTS]
    regular_repos = sorted(
        [r for r in repos if r not in HIGHLIGHTS],
        key=lambda r: (max(p["merged"] for p in grouped[r]), r.casefold()),
        reverse=True,
    )
    repos = highlight_repos + regular_repos
    cards = []
    for repo in repos:
        recent = sorted(grouped[repo], key=lambda p: p["merged"], reverse=True)
        display = LABELS.get(repo, repo.split("/")[-1].replace("-", " "))
        count = len(recent)
        is_highlight = repo in HIGHLIGHTS
        badges = []
        for pr in recent:
            badges.append(
                f'<a href="{escape(pr["url"], quote=True)}">'
                f'<img alt="PR #{pr["number"]} merged" '
                f'src="https://img.shields.io/badge/PR%20%23{pr["number"]}-MERGED-2ea44f?style=flat-square&amp;logo=github&amp;logoColor=white" /></a>'
            )
        repo_link = f"https://github.com/{quote(repo, safe='/')}"
        badge_slug = quote(display.replace("-", "--"), safe="")
        if is_highlight:
            header_badge = (
                f'https://img.shields.io/badge/{badge_slug}-HIGHLIGHT-f59e0b'
                f'?style=for-the-badge&amp;logo=github&amp;logoColor=white'
            )
            count_line = f'<b>⭐ Highlight · {count} merged PR{"s" if count != 1 else ""}</b>'
            desc_line = escape(HIGHLIGHTS[repo][:115])
        else:
            header_badge = (
                f'https://img.shields.io/badge/{badge_slug}-OPEN%20SOURCE-0e75b6'
                f'?style=for-the-badge&amp;logo=github&amp;logoColor=white'
            )
            count_line = f'<b>{count} merged PR{"s" if count != 1 else ""}</b>'
            desc_line = escape(recent[0]["title"][:115])
        card = (
            '    <td align="center" valign="top" width="50%">\n'
            f'      <a href="{repo_link}"><img alt="{escape(display, quote=True)}" '
            f'src="{header_badge}" /></a>\n'
            f'      <p>{count_line}<br />'
            f'<sub>{desc_line}</sub></p>\n'
            f'      {" &nbsp; ".join(badges)}\n'
            '    </td>'
        )
        cards.append(card)
    rows = []
    for idx in range(0, len(cards), 2):
        pair = cards[idx:idx + 2]
        if len(pair) == 1:
            pair[0] = pair[0].replace('width="50%"', 'colspan="2" width="100%"', 1)
        rows.append("  <tr>\n" + "\n".join(pair) + "\n  </tr>")
    highlight_count = len(highlight_repos)
    summary_parts = []
    if highlight_count:
        summary_parts.append(f'<b>⭐ {highlight_count} highlight{"s" if highlight_count != 1 else ""}</b>')
    summary_parts.append(f'<b>{len(prs)}</b> merged PRs across <b>{len(repos)}</b> external repos')
    summary_parts.append('Refreshed automatically via GitHub Actions')
    summary_line = ' · '.join(summary_parts)
    return (
        f"{START}\n"
        '## 🌍 Open Source Contributions\n\n'
        f'<p align="center">{summary_line}</p>\n'
        '<table align="center">\n' + "\n".join(rows) + '\n</table>\n'
        f"{render_open_prs(open_prs)}"
        f'<p align="center"><sub>Last refreshed: {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}</sub></p>\n'
        f"{END}"
    )

def render_stats_card():
    """Render a dark statistics card using authenticated GitHub GraphQL data."""
    query = """query($login: String!) {
      user(login: $login) {
        repositories(ownerAffiliations: OWNER, privacy: PUBLIC) { totalCount }
        followers { totalCount }
        pullRequests(states: MERGED) { totalCount }
        contributionsCollection {
          contributionCalendar { totalContributions }
        }
      }
    }"""
    data = github_json(
        "https://api.github.com/graphql",
        {"query": query, "variables": {"login": USERNAME}},
    )
    user = data.get("data", {}).get("user")
    if not user:
        raise RuntimeError("GitHub stats query returned no user data")
    values = [
        ("Contributions / last year", user["contributionsCollection"]["contributionCalendar"]["totalContributions"]),
        ("Merged pull requests", user["pullRequests"]["totalCount"]),
        ("Public repositories", user["repositories"]["totalCount"]),
        ("Followers", user["followers"]["totalCount"]),
    ]
    items = []
    accents = ["#00dffc", "#64acff", "#4d9bff", "#236ce8"]
    for i, (label, value) in enumerate(values):
        col, row = i % 2, i // 2
        x = 32 + col * 252
        y = 104 + row * 72
        accent = accents[i % len(accents)]
        items.append(
            f'  <rect x="{x}" y="{y - 24}" width="3" height="36" rx="1.5" fill="{accent}" fill-opacity="0.9" />\n'
            f'  <text x="{x + 14}" y="{y - 2}" fill="#f1fbff" font-size="27" font-weight="700" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">{int(value):,}</text>\n'
            f'  <text x="{x + 14}" y="{y + 15}" fill="#c1d7f5" fill-opacity="0.72" font-size="11.5" '
            f'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">{escape(label)}</text>'
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="540" height="252" viewBox="0 0 540 252" role="img" aria-label="GitHub statistics for 0PeterAdel">\n'
        '  <defs>\n'
        '    <radialGradient id="night" cx="85%" cy="18%" r="72%">\n'
        '      <stop offset="0%" stop-color="#06132c" />\n'
        '      <stop offset="100%" stop-color="#010511" />\n'
        '    </radialGradient>\n'
        '    <linearGradient id="edge" x1="0" y1="0" x2="1" y2="1">\n'
        '      <stop offset="0%" stop-color="#236ce8" stop-opacity="0.65" />\n'
        '      <stop offset="50%" stop-color="#00dffc" stop-opacity="0.45" />\n'
        '      <stop offset="100%" stop-color="#2151aa" stop-opacity="0.65" />\n'
        '    </linearGradient>\n'
        '    <clipPath id="card">\n'
        '      <rect x="1" y="1" width="538" height="250" rx="14" />\n'
        '    </clipPath>\n'
        '  </defs>\n'
        '  <rect x="1" y="1" width="538" height="250" rx="14" fill="url(#night)" stroke="url(#edge)" stroke-width="1.2" />\n'
        '  <g clip-path="url(#card)" fill="none" opacity="0.26">\n'
        '    <g transform="translate(492 26) rotate(-22)">\n'
        '      <ellipse rx="148" ry="42" stroke="#236ce8" stroke-width="2" stroke-dasharray="6 5" />\n'
        '      <ellipse rx="108" ry="29" stroke="#00dffc" stroke-width="1.4" stroke-dasharray="3 6" />\n'
        '    </g>\n'
        '  </g>\n'
        '  <text x="32" y="39" fill="#fafcff" font-size="14" font-weight="700" letter-spacing="1.4" '
        'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">GITHUB STATS</text>\n'
        f'  <rect x="412" y="21" width="96" height="24" rx="12" fill="#092870" fill-opacity="0.55" stroke="#236ce8" stroke-opacity="0.55" />\n'
        f'  <text x="460" y="37" text-anchor="middle" fill="#00dffc" font-size="11.5" font-weight="600" '
        f'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">@{escape(USERNAME)}</text>\n'
        '  <line x1="32" y1="58" x2="508" y2="58" stroke="#2151aa" stroke-opacity="0.45" />\n'
        + "\n".join(items) + "\n"
        '  <line x1="32" y1="208" x2="508" y2="208" stroke="#2151aa" stroke-opacity="0.35" />\n'
        '  <text x="32" y="232" fill="#c1d7f5" fill-opacity="0.6" font-size="10.5" '
        'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">Refreshed automatically via GitHub Actions</text>\n'
        '</svg>\n'
    )

def replace_block(readme, start, end, replacement):
    if readme.count(start) != 1 or readme.count(end) != 1:
        raise RuntimeError(f"Missing or duplicate README markers: {start}, {end}")
    before, remainder = readme.split(start, 1)
    _, after = remainder.split(end, 1)
    return before + replacement + after


def main():
    readme = README.read_text(encoding="utf-8")
    prs = verified_merged_prs()
    open_prs = verified_open_prs()
    readme = replace_block(readme, START, END, render_contributions(prs, open_prs))
    stats_svg = render_stats_card()
    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(stats_svg, encoding="utf-8")
    README.write_text(readme, encoding="utf-8")
    print(f"Updated {len(prs)} merged PRs across {len({p['repo'] for p in prs})} external repositories; {len(open_prs)} open PRs")


if __name__ == "__main__":
    main()

