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
    """Render the fluted iridescent glassmorphism hero banner SVG with live GitHub stats."""
    icons = [
        '<circle cx="8" cy="8" r="2.4" fill="none" stroke="{c}" stroke-width="1.5"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/>',
        '<circle cx="4.5" cy="4" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="{c}" stroke-width="1.5"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="{c}" stroke-width="1.5"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="{c}" stroke-width="1.5"/>',
        '<path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="{c}" stroke-width="1.4" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="{c}" stroke-width="1.2" stroke-opacity="0.78"/>',
        '<circle cx="6" cy="5.8" r="2.2" fill="none" stroke="{c}" stroke-width="1.4"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="{c}" stroke-width="1.3" stroke-opacity="0.8"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="{c}" stroke-width="1.3" stroke-linecap="round" stroke-opacity="0.8"/>',
    ]
    labels = ["Contributions", "Merged PRs", "Public repos", "Followers"]
    strip_x, strip_y, strip_w, strip_h = 64, 280, 712, 86
    col_w = strip_w / 4
    cols = []
    for i, (_, value) in enumerate(values[:4]):
        cx = strip_x + i * col_w
        icon_color = "#f8fafc" if i == 0 else "#e2e8f0"
        icon = icons[i].format(c=icon_color)
        divider = (
            f'    <line x1="{cx:.0f}" y1="{strip_y + 18}" x2="{cx:.0f}" y2="{strip_y + strip_h - 18}" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>\n'
            if i > 0 else ""
        )
        delay = f"{0.06 + i * 0.08:.2f}s"
        cols.append(
            f'{divider}'
            f'    <g class="col" style="animation-delay:{delay}">\n'
            f'      <g transform="translate({cx + 22:.0f} {strip_y + 20})">{icon}</g>\n'
            f'      <text x="{cx + 46:.0f}" y="{strip_y + 33}" fill="#e2e8f0" fill-opacity="0.78" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{labels[i]}</text>\n'
            f'      <text x="{cx + 22:.0f}" y="{strip_y + 68}" fill="#ffffff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{int(value):,}</text>\n'
            f'    </g>'
        )
    svg_template = '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="412" viewBox="0 0 1280 412" role="img" aria-labelledby="hero-title hero-desc">\n  <title id="hero-title">Peter Adel — AI Engineer · Open Source · Research</title>\n  <desc id="hero-desc">Fluted iridescent glass GitHub profile banner with live stats and profile.py card for @0PeterAdel.</desc>\n  <defs>\n    <!-- Deep velvet obsidian base -->\n    <linearGradient id="velvetBase" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#090612"/>\n      <stop offset="50%" stop-color="#0d091b"/>\n      <stop offset="100%" stop-color="#07050f"/>\n    </linearGradient>\n\n    <!-- Iridescent silk aurora ribbon gradients -->\n    <linearGradient id="ribbonViolet" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#7c3aed" stop-opacity="0.78"/>\n      <stop offset="52%" stop-color="#c026d3" stop-opacity="0.64"/>\n      <stop offset="100%" stop-color="#4f46e5" stop-opacity="0.45"/>\n    </linearGradient>\n    <linearGradient id="ribbonRose" x1="0" y1="1" x2="1" y2="0">\n      <stop offset="0%" stop-color="#ec4899" stop-opacity="0.58"/>\n      <stop offset="50%" stop-color="#f472b6" stop-opacity="0.42"/>\n      <stop offset="100%" stop-color="#a855f7" stop-opacity="0.35"/>\n    </linearGradient>\n    <radialGradient id="ribbonAqua" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#2dd4bf" stop-opacity="0.46"/>\n      <stop offset="55%" stop-color="#38bdf8" stop-opacity="0.26"/>\n      <stop offset="100%" stop-color="#0ea5e9" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="ribbonAmber" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#fb923c" stop-opacity="0.40"/>\n      <stop offset="55%" stop-color="#facc15" stop-opacity="0.18"/>\n      <stop offset="100%" stop-color="#f59e0b" stop-opacity="0"/>\n    </radialGradient>\n\n    <!-- Signature vertical fluted / reeded glass refraction pattern -->\n    <linearGradient id="fluteGrad" x1="0" y1="0" x2="1" y2="0">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.16"/>\n      <stop offset="18%" stop-color="#ffffff" stop-opacity="0.03"/>\n      <stop offset="52%" stop-color="#000000" stop-opacity="0.24"/>\n      <stop offset="86%" stop-color="#05030b" stop-opacity="0.30"/>\n      <stop offset="100%" stop-color="#e9d5ff" stop-opacity="0.12"/>\n    </linearGradient>\n    <pattern id="flutedGlass" width="20" height="412" patternUnits="userSpaceOnUse">\n      <rect width="20" height="412" fill="url(#fluteGrad)"/>\n      <line x1="0.5" y1="0" x2="0.5" y2="412" stroke="#ffffff" stroke-opacity="0.07" stroke-width="1"/>\n    </pattern>\n\n    <!-- Translucent dark frosted panels -->\n    <linearGradient id="cardGlass" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.09"/>\n      <stop offset="48%" stop-color="#090612" stop-opacity="0.44"/>\n      <stop offset="100%" stop-color="#e9d5ff" stop-opacity="0.07"/>\n    </linearGradient>\n\n    <!-- Razor-sharp translucent white glass rim -->\n    <linearGradient id="glassRim" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.44"/>\n      <stop offset="35%" stop-color="#ffffff" stop-opacity="0.16"/>\n      <stop offset="72%" stop-color="#d8b4fe" stop-opacity="0.14"/>\n      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.34"/>\n    </linearGradient>\n\n    <!-- Soft top rim highlight -->\n    <linearGradient id="topRim" x1="0" y1="0" x2="1" y2="0">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.06"/>\n      <stop offset="28%" stop-color="#ffffff" stop-opacity="0.42"/>\n      <stop offset="72%" stop-color="#e9d5ff" stop-opacity="0.22"/>\n      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.05"/>\n    </linearGradient>\n\n    <filter id="auroraBlur" x="-30%" y="-30%" width="160%" height="160%">\n      <feGaussianBlur stdDeviation="44"/>\n    </filter>\n    <filter id="txtShadow" x="-10%" y="-10%" width="120%" height="130%">\n      <feDropShadow dx="0" dy="1.5" stdDeviation="2.5" flood-color="#05030b" flood-opacity="0.55"/>\n    </filter>\n    <clipPath id="cardClip">\n      <rect x="1" y="1" width="1278" height="410" rx="22"/>\n    </clipPath>\n  </defs>\n  <style>\n    @keyframes blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }\n    @keyframes fadeUp { from { opacity: 0.01; transform: translateY(5px); } to { opacity: 1; transform: translateY(0); } }\n    @keyframes driftA { 0%,100% { transform: translate(0px, 0px) rotate(-8deg); } 50% { transform: translate(34px, -18px) rotate(-4deg); } }\n    @keyframes driftB { 0%,100% { transform: translate(0px, 0px) rotate(6deg); } 50% { transform: translate(-28px, 16px) rotate(10deg); } }\n    .cursor { animation: blink 1.15s steps(1) infinite; }\n    .col { animation: fadeUp 0.6s cubic-bezier(0.22,1,0.36,1) both; }\n    .term-card { animation: fadeUp 0.65s cubic-bezier(0.22,1,0.36,1) 0.14s both; }\n    .aurora-a { transform-origin: 540px 210px; animation: driftA 15s ease-in-out infinite; }\n    .aurora-b { transform-origin: 860px 240px; animation: driftB 18s ease-in-out infinite; }\n    @media (prefers-reduced-motion: reduce) {\n      .cursor,.col,.term-card,.aurora-a,.aurora-b { animation: none !important; }\n    }\n  </style>\n\n  <g clip-path="url(#cardClip)">\n    <!-- Deep velvet obsidian base -->\n    <rect width="1280" height="412" fill="url(#velvetBase)"/>\n\n    <!-- Flowing iridescent silk aurora behind the fluted glass -->\n    <g filter="url(#auroraBlur)">\n      <path class="aurora-a" d="M 110 290 C 260 60, 560 40, 740 210 C 890 350, 1080 120, 1240 240 L 1220 350 C 980 280, 760 430, 540 280 C 370 165, 220 360, 80 340 Z" fill="url(#ribbonViolet)"/>\n      <path class="aurora-b" d="M 220 360 C 420 180, 690 250, 910 130 C 1070 42, 1180 110, 1260 180 L 1230 285 C 1030 210, 820 390, 600 320 C 410 260, 310 385, 190 395 Z" fill="url(#ribbonRose)"/>\n      <ellipse class="aurora-b" cx="1080" cy="95" rx="260" ry="120" fill="url(#ribbonAqua)"/>\n      <ellipse class="aurora-a" cx="620" cy="378" rx="290" ry="96" fill="url(#ribbonAmber)"/>\n      <ellipse cx="260" cy="250" rx="190" ry="88" fill="url(#ribbonAqua)" opacity="0.45"/>\n    </g>\n\n    <!-- Signature Vertical Fluted / Reeded Glass Layer -->\n    <rect width="1280" height="412" fill="url(#flutedGlass)" opacity="0.92"/>\n\n    <!-- Subtle top rim specular sheen -->\n    <line x1="28" y1="2" x2="1252" y2="2" stroke="url(#topRim)" stroke-width="1.2"/>\n\n    <!-- Left column: outlined glass @username pill, crisp white title, subtitle, unified glass stats strip -->\n    <g>\n      <rect x="64" y="54" width="146" height="34" rx="17" fill="#090612" fill-opacity="0.34" stroke="#ffffff" stroke-opacity="0.38" stroke-width="1.1"/>\n      <text x="137" y="76" text-anchor="middle" fill="#ffffff" font-size="14" font-weight="600" letter-spacing="0.2" filter="url(#txtShadow)" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">@0PeterAdel</text>\n    </g>\n\n    <text x="62" y="170" fill="#ffffff" font-size="70" font-weight="800" letter-spacing="-2.4" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Peter Adel</text>\n    <text x="65" y="212" fill="#e2e8f0" fill-opacity="0.9" font-size="19.5" font-weight="400" letter-spacing="0.2" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">\n      AI Engineer<tspan fill="#d8b4fe" fill-opacity="0.8">  /  </tspan>Open Source<tspan fill="#d8b4fe" fill-opacity="0.8">  /  </tspan>Research\n    </text>\n\n    <rect x="64" y="242" width="52" height="2" rx="1" fill="#ffffff" fill-opacity="0.72"/>\n    <line x1="124" y1="243" x2="776" y2="243" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>\n\n    <!-- Unified Frosted Glass Stats Strip -->\n    <rect x="64" y="280" width="712" height="86" rx="14" fill="url(#cardGlass)" stroke="url(#glassRim)" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.06s">\n      <g transform="translate(86 300)"><circle cx="8" cy="8" r="2.4" fill="none" stroke="#f8fafc" stroke-width="1.5"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="#f8fafc" stroke-width="1.5" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="#f8fafc" stroke-width="1.5" stroke-linecap="round"/></g>\n      <text x="110" y="313" fill="#e2e8f0" fill-opacity="0.78" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Contributions</text>\n      <text x="86" y="348" fill="#ffffff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">1,715</text>\n    </g>\n    <line x1="242" y1="298" x2="242" y2="348" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.14s">\n      <g transform="translate(264 300)"><circle cx="4.5" cy="4" r="1.8" fill="none" stroke="#e2e8f0" stroke-width="1.5"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="#e2e8f0" stroke-width="1.5"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="#e2e8f0" stroke-width="1.5"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="#e2e8f0" stroke-width="1.5"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="#e2e8f0" stroke-width="1.5"/></g>\n      <text x="288" y="313" fill="#e2e8f0" fill-opacity="0.78" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Merged PRs</text>\n      <text x="264" y="348" fill="#ffffff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">208</text>\n    </g>\n    <line x1="420" y1="298" x2="420" y2="348" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.22s">\n      <g transform="translate(442 300)"><path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="#e2e8f0" stroke-width="1.4" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="#e2e8f0" stroke-width="1.2" stroke-opacity="0.78"/></g>\n      <text x="466" y="313" fill="#e2e8f0" fill-opacity="0.78" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Public repos</text>\n      <text x="442" y="348" fill="#ffffff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">44</text>\n    </g>\n    <line x1="598" y1="298" x2="598" y2="348" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.30s">\n      <g transform="translate(620 300)"><circle cx="6" cy="5.8" r="2.2" fill="none" stroke="#e2e8f0" stroke-width="1.4"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="#e2e8f0" stroke-width="1.4" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="#e2e8f0" stroke-width="1.3" stroke-opacity="0.8"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="#e2e8f0" stroke-width="1.3" stroke-linecap="round" stroke-opacity="0.8"/></g>\n      <text x="644" y="313" fill="#e2e8f0" fill-opacity="0.78" font-size="11.5" font-weight="500" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Followers</text>\n      <text x="620" y="348" fill="#ffffff" font-size="28" font-weight="700" letter-spacing="-0.6" filter="url(#txtShadow)" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">35</text>\n    </g>\n\n    <!-- Right column: Translucent Dark Frosted profile.py Card -->\n    <g class="term-card">\n      <rect x="828" y="54" width="388" height="312" rx="16" fill="url(#cardGlass)" stroke="url(#glassRim)" stroke-width="1"/>\n      <circle cx="852" cy="76" r="4.2" fill="#ffffff" fill-opacity="0.34"/>\n      <circle cx="868" cy="76" r="4.2" fill="#ffffff" fill-opacity="0.24"/>\n      <circle cx="884" cy="76" r="4.2" fill="#ffffff" fill-opacity="0.16"/>\n      <text x="1022" y="80" text-anchor="middle" fill="#e2e8f0" fill-opacity="0.72" font-size="11.5" font-weight="500" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">profile.py</text>\n      <line x1="828" y1="98" x2="1216" y2="98" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1"/>\n\n      <g font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace" font-size="13.5" filter="url(#txtShadow)">\n        <text x="854" y="132"><tspan fill="#c4b5fd" font-weight="600">class</tspan><tspan fill="#ffffff" font-weight="600"> PeterAdel</tspan><tspan fill="#94a3b8">:</tspan></text>\n        <text x="876" y="159"><tspan fill="#e2e8f0">role</tspan><tspan fill="#94a3b8"> = </tspan><tspan fill="#99f6e4">"AI Engineer"</tspan></text>\n        <text x="876" y="186"><tspan fill="#e2e8f0">focus</tspan><tspan fill="#94a3b8"> = [</tspan></text>\n        <text x="898" y="211"><tspan fill="#99f6e4">"Android AI agents"</tspan><tspan fill="#94a3b8">,</tspan></text>\n        <text x="898" y="236"><tspan fill="#99f6e4">"MCP &amp; local tooling"</tspan><tspan fill="#94a3b8">,</tspan></text>\n        <text x="898" y="261"><tspan fill="#99f6e4">"Linux desktop"</tspan><tspan fill="#94a3b8">,</tspan></text>\n        <text x="876" y="286"><tspan fill="#94a3b8">]</tspan></text>\n        <text x="876" y="313"><tspan fill="#e2e8f0">paper</tspan><tspan fill="#94a3b8"> = </tspan><tspan fill="#99f6e4">"arXiv:2611.24958"</tspan></text>\n      </g>\n\n      <line x1="828" y1="330" x2="1216" y2="330" stroke="#ffffff" stroke-opacity="0.14" stroke-width="1"/>\n      <text x="854" y="352" fill="#c4b5fd" font-size="12" font-weight="700" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">&gt;</text>\n      <text x="872" y="352" fill="#e2e8f0" fill-opacity="0.88" font-size="12" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">open_source=True</text>\n      <rect class="cursor" x="994" y="341" width="7" height="14" rx="1" fill="#ffffff"/>\n    </g>\n  </g>\n\n  <!-- Crisp razor-thin outer glass frame -->\n  <rect x="1" y="1" width="1278" height="410" rx="22" fill="none" stroke="url(#glassRim)" stroke-width="1.2"/>\n</svg>\n'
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

