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

HERO_PATH = Path("assets/peter-adel-orbits.svg")


def fetch_profile_stats():
    """Fetch authenticated live GitHub statistics via GraphQL."""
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
    return [
        ("Contributions / last year", user["contributionsCollection"]["contributionCalendar"]["totalContributions"]),
        ("Merged pull requests", user["pullRequests"]["totalCount"]),
        ("Public repositories", user["repositories"]["totalCount"]),
        ("Followers", user["followers"]["totalCount"]),
    ]


def render_hero_banner(values):
    """Render the frosted water-and-ice glass hero banner SVG with live GitHub stats."""
    icons = [
        '<circle cx="8" cy="8" r="2.4" fill="none" stroke="{c}" stroke-width="1.5"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/>',
        '<circle cx="4.5" cy="4" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="{c}" stroke-width="1.5"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="{c}" stroke-width="1.5"/>',
        '<path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="{c}" stroke-width="1.4" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="{c}" stroke-width="1.2" stroke-opacity="0.78"/>',
        '<circle cx="6" cy="5.8" r="2.2" fill="none" stroke="{c}" stroke-width="1.4"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="{c}" stroke-width="1.3" stroke-opacity="0.8"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="{c}" stroke-width="1.3" stroke-linecap="round" stroke-opacity="0.8"/>',
    ]
    labels = ["Contributions", "Merged PRs", "Public repos", "Followers"]
    strip_x, strip_y, strip_w, strip_h = 64, 282, 712, 84
    col_w = strip_w / 4
    cols = []
    for i, (_, value) in enumerate(values[:4]):
        cx = strip_x + i * col_w
        icon_color = "#e0f2fe" if i == 0 else "#bae6fd"
        icon = icons[i].format(c=icon_color)
        divider = (
            f'    <line x1="{cx:.0f}" y1="{strip_y + 16}" x2="{cx:.0f}" y2="{strip_y + strip_h - 16}" stroke="#e0f2fe" stroke-opacity="0.18" stroke-width="1"/>\n'
            if i > 0 else ""
        )
        delay = f"{0.06 + i * 0.08:.2f}s"
        cols.append(
            f'{divider}'
            f'    <g class="col" style="animation-delay:{delay}">\n'
            f'      <g transform="translate({cx + 22:.0f} {strip_y + 19})">{icon}</g>\n'
            f'      <text x="{cx + 46:.0f}" y="{strip_y + 32}" fill="#d6eaf8" fill-opacity="0.84" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{labels[i]}</text>\n'
            f'      <text x="{cx + 22:.0f}" y="{strip_y + 66}" fill="#f8fcff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{int(value):,}</text>\n'
            f'    </g>'
        )
    svg_template = '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="412" viewBox="0 0 1280 412" role="img" aria-labelledby="hero-title hero-desc">\n  <title id="hero-title">Peter Adel — AI Engineer · Open Source · Research</title>\n  <desc id="hero-desc">Frosted water-and-ice glass GitHub profile banner with live stats and profile.py card for @0PeterAdel.</desc>\n  <defs>\n    <!-- Translucent glacial water glass base (works on both dark & light themes) -->\n    <linearGradient id="glassBase" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#0f2538" stop-opacity="0.72"/>\n      <stop offset="48%" stop-color="#0b1d2e" stop-opacity="0.58"/>\n      <stop offset="100%" stop-color="#123047" stop-opacity="0.68"/>\n    </linearGradient>\n\n    <!-- Frosted panel fill for inner cards (stats strip & profile.py) -->\n    <linearGradient id="glassPanel" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#e0f2fe" stop-opacity="0.16"/>\n      <stop offset="50%" stop-color="#bae6fd" stop-opacity="0.06"/>\n      <stop offset="100%" stop-color="#7dd3fc" stop-opacity="0.11"/>\n    </linearGradient>\n\n    <!-- Subtle top-left ice specular pill fill -->\n    <linearGradient id="pillFill" x1="0" y1="0" x2="0" y2="1">\n      <stop offset="0%" stop-color="#f0f9ff" stop-opacity="0.22"/>\n      <stop offset="100%" stop-color="#bae6fd" stop-opacity="0.09"/>\n    </linearGradient>\n\n    <!-- Carved glass border (specular white/ice top-left, softer bottom-right) -->\n    <linearGradient id="glassEdge" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.58"/>\n      <stop offset="32%" stop-color="#bae6fd" stop-opacity="0.24"/>\n      <stop offset="72%" stop-color="#38bdf8" stop-opacity="0.16"/>\n      <stop offset="100%" stop-color="#e0f2fe" stop-opacity="0.42"/>\n    </linearGradient>\n\n    <!-- Inner panel specular border -->\n    <linearGradient id="panelEdge" x1="0" y1="0" x2="0" y2="1">\n      <stop offset="0%" stop-color="#f0f9ff" stop-opacity="0.42"/>\n      <stop offset="45%" stop-color="#bae6fd" stop-opacity="0.14"/>\n      <stop offset="100%" stop-color="#e0f2fe" stop-opacity="0.22"/>\n    </linearGradient>\n\n    <!-- Diagonal liquid-water sheen sweep -->\n    <linearGradient id="sheenGrad" x1="0" y1="0" x2="1" y2="0.2">\n      <stop offset="0%" stop-color="#e0f2fe" stop-opacity="0"/>\n      <stop offset="48%" stop-color="#e0f2fe" stop-opacity="0.11"/>\n      <stop offset="56%" stop-color="#ffffff" stop-opacity="0.16"/>\n      <stop offset="100%" stop-color="#e0f2fe" stop-opacity="0"/>\n    </linearGradient>\n\n    <!-- Soft top rim light reflection -->\n    <linearGradient id="topRim" x1="0" y1="0" x2="1" y2="0">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.05"/>\n      <stop offset="28%" stop-color="#ffffff" stop-opacity="0.52"/>\n      <stop offset="68%" stop-color="#bae6fd" stop-opacity="0.28"/>\n      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.04"/>\n    </linearGradient>\n\n    <!-- Water / glacial ambient mist blooms -->\n    <radialGradient id="iceBloom1" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#7dd3fc" stop-opacity="0.34"/>\n      <stop offset="60%" stop-color="#38bdf8" stop-opacity="0.10"/>\n      <stop offset="100%" stop-color="#0c4a6e" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="iceBloom2" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#e0f2fe" stop-opacity="0.26"/>\n      <stop offset="55%" stop-color="#93c5fd" stop-opacity="0.09"/>\n      <stop offset="100%" stop-color="#0c4a6e" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="iceBloom3" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#a5f3fc" stop-opacity="0.22"/>\n      <stop offset="100%" stop-color="#082f49" stop-opacity="0"/>\n    </radialGradient>\n\n    <filter id="mistBlur" x="-30%" y="-30%" width="160%" height="160%">\n      <feGaussianBlur stdDeviation="44"/>\n    </filter>\n    <filter id="txtShadow" x="-10%" y="-10%" width="120%" height="130%">\n      <feDropShadow dx="0" dy="1.5" stdDeviation="2.2" flood-color="#04111d" flood-opacity="0.42"/>\n    </filter>\n    <clipPath id="cardClip">\n      <rect x="1" y="1" width="1278" height="410" rx="20"/>\n    </clipPath>\n  </defs>\n  <style>\n    @keyframes blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }\n    @keyframes fadeUp { from { opacity: 0.01; transform: translateY(5px); } to { opacity: 1; transform: translateY(0); } }\n    @keyframes drift1 { 0%,100% { transform: translate(0px, 0px); } 50% { transform: translate(28px, -16px); } }\n    @keyframes drift2 { 0%,100% { transform: translate(0px, 0px); } 50% { transform: translate(-24px, 18px); } }\n    @keyframes sheen { 0% { transform: translateX(-520px) skewX(-18deg); } 100% { transform: translateX(1580px) skewX(-18deg); } }\n    .cursor { animation: blink 1.15s steps(1) infinite; }\n    .col { animation: fadeUp 0.6s cubic-bezier(0.22,1,0.36,1) both; }\n    .term-card { animation: fadeUp 0.65s cubic-bezier(0.22,1,0.36,1) 0.14s both; }\n    .mist-a { animation: drift1 16s ease-in-out infinite; }\n    .mist-b { animation: drift2 20s ease-in-out infinite; }\n    .water-sheen { animation: sheen 11s ease-in-out infinite; }\n    @media (prefers-reduced-motion: reduce) {\n      .cursor,.col,.term-card,.mist-a,.mist-b,.water-sheen { animation: none !important; }\n    }\n  </style>\n\n  <g clip-path="url(#cardClip)">\n    <!-- Transparent frosted glacial glass base -->\n    <rect width="1280" height="412" fill="url(#glassBase)"/>\n\n    <!-- Soft drifting water/ice caustics behind the glass -->\n    <g filter="url(#mistBlur)">\n      <ellipse class="mist-a" cx="220" cy="64" rx="280" ry="170" fill="url(#iceBloom1)"/>\n      <ellipse class="mist-b" cx="1060" cy="110" rx="300" ry="190" fill="url(#iceBloom2)"/>\n      <ellipse class="mist-a" cx="760" cy="390" rx="270" ry="140" fill="url(#iceBloom3)"/>\n    </g>\n\n    <!-- Ultra-subtle diagonal frosted reflection across the pane -->\n    <rect class="water-sheen" x="0" y="-40" width="260" height="500" fill="url(#sheenGrad)"/>\n\n    <!-- Top horizontal liquid-glass rim highlight -->\n    <line x1="24" y1="2" x2="1256" y2="2" stroke="url(#topRim)" stroke-width="1.2"/>\n\n    <!-- Left column: crisp frosted @username pill, name, subtitle, divider, glass stats strip -->\n    <g>\n      <rect x="64" y="54" width="144" height="32" rx="16" fill="url(#pillFill)" stroke="url(#panelEdge)" stroke-width="1"/>\n      <text x="136" y="75" text-anchor="middle" fill="#f8fcff" font-size="14" font-weight="600" letter-spacing="0.2" filter="url(#txtShadow)" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">@0PeterAdel</text>\n    </g>\n\n    <text x="62" y="170" fill="#f8fcff" font-size="68" font-weight="700" letter-spacing="-2.2" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Peter Adel</text>\n    <text x="65" y="212" fill="#d8ecf8" fill-opacity="0.9" font-size="19.5" font-weight="400" letter-spacing="0.2" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">\n      AI Engineer<tspan fill="#7dd3fc" fill-opacity="0.7">  /  </tspan>Open Source<tspan fill="#7dd3fc" fill-opacity="0.7">  /  </tspan>Research\n    </text>\n\n    <rect x="64" y="242" width="48" height="2.2" rx="1.1" fill="#bae6fd" fill-opacity="0.85"/>\n    <line x1="120" y1="243" x2="776" y2="243" stroke="#e0f2fe" stroke-opacity="0.2" stroke-width="1"/>\n\n    <!-- Unified Frosted Ice Stats Strip -->\n    <rect x="64" y="282" width="712" height="84" rx="14" fill="url(#glassPanel)" stroke="url(#panelEdge)" stroke-width="1"/>\n    <line x1="82" y1="283" x2="758" y2="283" stroke="#ffffff" stroke-opacity="0.28" stroke-width="0.9"/>\n    <g class="col" style="animation-delay:0.06s">\n      <g transform="translate(86 301)"><circle cx="8" cy="8" r="2.4" fill="none" stroke="#e0f2fe" stroke-width="1.5"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="#e0f2fe" stroke-width="1.5" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="#e0f2fe" stroke-width="1.5" stroke-linecap="round"/></g>\n      <text x="110" y="314" fill="#d6eaf8" fill-opacity="0.84" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Contributions</text>\n      <text x="86" y="348" fill="#f8fcff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">1,715</text>\n    </g>\n    <line x1="242" y1="298" x2="242" y2="350" stroke="#e0f2fe" stroke-opacity="0.18" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.14s">\n      <g transform="translate(264 301)"><circle cx="4.5" cy="4" r="1.8" fill="none" stroke="#bae6fd" stroke-width="1.5"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="#bae6fd" stroke-width="1.5"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="#bae6fd" stroke-width="1.5"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="#bae6fd" stroke-width="1.5"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="#bae6fd" stroke-width="1.5"/></g>\n      <text x="288" y="314" fill="#d6eaf8" fill-opacity="0.84" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Merged PRs</text>\n      <text x="264" y="348" fill="#f8fcff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">208</text>\n    </g>\n    <line x1="420" y1="298" x2="420" y2="350" stroke="#e0f2fe" stroke-opacity="0.18" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.22s">\n      <g transform="translate(442 301)"><path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="#bae6fd" stroke-width="1.4" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="#bae6fd" stroke-width="1.2" stroke-opacity="0.78"/></g>\n      <text x="466" y="314" fill="#d6eaf8" fill-opacity="0.84" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Public repos</text>\n      <text x="442" y="348" fill="#f8fcff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">44</text>\n    </g>\n    <line x1="598" y1="298" x2="598" y2="350" stroke="#e0f2fe" stroke-opacity="0.18" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.30s">\n      <g transform="translate(620 301)"><circle cx="6" cy="5.8" r="2.2" fill="none" stroke="#bae6fd" stroke-width="1.4"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="#bae6fd" stroke-width="1.4" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="#bae6fd" stroke-width="1.3" stroke-opacity="0.8"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="#bae6fd" stroke-width="1.3" stroke-linecap="round" stroke-opacity="0.8"/></g>\n      <text x="644" y="314" fill="#d6eaf8" fill-opacity="0.84" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Followers</text>\n      <text x="620" y="348" fill="#f8fcff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">35</text>\n    </g>\n\n    <!-- Right column: Frosted Glass profile.py Terminal Card -->\n    <g class="term-card">\n      <rect x="828" y="54" width="388" height="312" rx="14" fill="url(#glassPanel)" stroke="url(#panelEdge)" stroke-width="1"/>\n      <line x1="846" y1="55" x2="1198" y2="55" stroke="#ffffff" stroke-opacity="0.32" stroke-width="0.9"/>\n      <!-- Frosted monochrome window dots -->\n      <circle cx="852" cy="76" r="4.2" fill="#e0f2fe" fill-opacity="0.35"/>\n      <circle cx="868" cy="76" r="4.2" fill="#e0f2fe" fill-opacity="0.28"/>\n      <circle cx="884" cy="76" r="4.2" fill="#e0f2fe" fill-opacity="0.22"/>\n      <text x="1022" y="80" text-anchor="middle" fill="#cfe6f5" fill-opacity="0.8" font-size="11.5" font-weight="500" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">profile.py</text>\n      <line x1="828" y1="98" x2="1216" y2="98" stroke="#e0f2fe" stroke-opacity="0.16" stroke-width="1"/>\n\n      <!-- Crisp frosted syntax colors -->\n      <g font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace" font-size="13.5" filter="url(#txtShadow)">\n        <text x="854" y="132"><tspan fill="#7dd3fc">class</tspan><tspan fill="#f8fcff"> PeterAdel</tspan><tspan fill="#94b8d0">:</tspan></text>\n        <text x="876" y="159"><tspan fill="#dcecf7">role</tspan><tspan fill="#94b8d0"> = </tspan><tspan fill="#b6f0e0">"AI Engineer"</tspan></text>\n        <text x="876" y="186"><tspan fill="#dcecf7">focus</tspan><tspan fill="#94b8d0"> = [</tspan></text>\n        <text x="898" y="211"><tspan fill="#b6f0e0">"Android AI agents"</tspan><tspan fill="#94b8d0">,</tspan></text>\n        <text x="898" y="236"><tspan fill="#b6f0e0">"MCP &amp; local tooling"</tspan><tspan fill="#94b8d0">,</tspan></text>\n        <text x="898" y="261"><tspan fill="#b6f0e0">"Linux desktop"</tspan><tspan fill="#94b8d0">,</tspan></text>\n        <text x="876" y="286"><tspan fill="#94b8d0">]</tspan></text>\n        <text x="876" y="313"><tspan fill="#dcecf7">paper</tspan><tspan fill="#94b8d0"> = </tspan><tspan fill="#b6f0e0">"arXiv:2611.24958"</tspan></text>\n      </g>\n\n      <line x1="828" y1="330" x2="1216" y2="330" stroke="#e0f2fe" stroke-opacity="0.16" stroke-width="1"/>\n      <text x="854" y="352" fill="#7dd3fc" font-size="12" font-weight="600" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">&gt;</text>\n      <text x="872" y="352" fill="#d8ecf8" fill-opacity="0.88" font-size="12" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">open_source=True</text>\n      <rect class="cursor" x="994" y="341" width="7" height="14" rx="1" fill="#e0f2fe"/>\n    </g>\n  </g>\n\n  <!-- Crisp specular outer glass edge + faint inner frost lip -->\n  <rect x="2" y="2" width="1276" height="408" rx="19" fill="none" stroke="#ffffff" stroke-opacity="0.12" stroke-width="1"/>\n  <rect x="1" y="1" width="1278" height="410" rx="20" fill="none" stroke="url(#glassEdge)" stroke-width="1.3"/>\n</svg>\n'
    old_strip_start = svg_template.index('    <g class="col"')
    old_strip_end = svg_template.index('    <!-- Right column:')
    svg = svg_template[:old_strip_start] + "\n".join(cols) + "\n\n" + svg_template[old_strip_end:]
    svg = svg.replace("@0PeterAdel", f"@{escape(USERNAME)}")
    return svg

def render_stats_card(values=None):
    """Render a dark statistics card using authenticated GitHub GraphQL data."""
    if values is None:
        values = fetch_profile_stats()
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
    live_values = fetch_profile_stats()
    stats_svg = render_stats_card(live_values)
    hero_svg = render_hero_banner(live_values)
    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(stats_svg, encoding="utf-8")
    HERO_PATH.write_text(hero_svg, encoding="utf-8")
    README.write_text(readme, encoding="utf-8")
    print(f"Updated {len(prs)} merged PRs across {len({p['repo'] for p in prs})} external repositories; {len(open_prs)} open PRs")


if __name__ == "__main__":
    main()

