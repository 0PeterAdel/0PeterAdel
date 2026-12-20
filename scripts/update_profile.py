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
    """Render the dreamy pastel iridescent glass hero banner SVG with live GitHub stats."""
    icons = [
        '<circle cx="8" cy="8" r="2.4" fill="none" stroke="{c}" stroke-width="1.6"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="{c}" stroke-width="1.6" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="{c}" stroke-width="1.6" stroke-linecap="round"/>',
        '<circle cx="4.5" cy="4" r="1.8" fill="none" stroke="{c}" stroke-width="1.6"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="{c}" stroke-width="1.6"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="{c}" stroke-width="1.6"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="{c}" stroke-width="1.6"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="{c}" stroke-width="1.6"/>',
        '<path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="{c}" stroke-width="1.5" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="{c}" stroke-width="1.3" stroke-opacity="0.78"/>',
        '<circle cx="6" cy="5.8" r="2.2" fill="none" stroke="{c}" stroke-width="1.5"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="{c}" stroke-width="1.4" stroke-opacity="0.82"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="{c}" stroke-width="1.4" stroke-linecap="round" stroke-opacity="0.82"/>',
    ]
    labels = ["Contributions", "Merged PRs", "Public repos", "Followers"]
    icon_colors = ["#6d28d9", "#2563eb", "#7c3aed", "#0284c7"]
    strip_x, strip_y, strip_w, strip_h = 64, 280, 712, 86
    col_w = strip_w / 4
    cols = []
    for i, (_, value) in enumerate(values[:4]):
        cx = strip_x + i * col_w
        icon = icons[i].format(c=icon_colors[i])
        divider = (
            f'    <line x1="{cx:.0f}" y1="{strip_y + 18}" x2="{cx:.0f}" y2="{strip_y + strip_h - 18}" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n'
            if i > 0 else ""
        )
        delay = f"{0.06 + i * 0.08:.2f}s"
        cols.append(
            f'{divider}'
            f'    <g class="col" style="animation-delay:{delay}">\n'
            f'      <g transform="translate({cx + 22:.0f} {strip_y + 20})">{icon}</g>\n'
            f'      <text x="{cx + 46:.0f}" y="{strip_y + 33}" fill="#444872" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{labels[i]}</text>\n'
            f'      <text x="{cx + 22:.0f}" y="{strip_y + 68}" fill="#1e1b4b" font-size="28" font-weight="800" letter-spacing="-0.6" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{int(value):,}</text>\n'
            f'    </g>'
        )
    svg_template = '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="412" viewBox="0 0 1280 412" role="img" aria-labelledby="hero-title hero-desc">\n  <title id="hero-title">Peter Adel — AI Engineer · Open Source · Research</title>\n  <desc id="hero-desc">Dreamy pastel iridescent glass GitHub profile banner with live stats and profile.py card for @0PeterAdel.</desc>\n  <defs>\n    <!-- Pastel rose / lavender / cloud-white / sky-blue base -->\n    <linearGradient id="cloudSky" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#fff1f7"/>\n      <stop offset="30%" stop-color="#f8edff"/>\n      <stop offset="68%" stop-color="#e3ecff"/>\n      <stop offset="100%" stop-color="#bae6fd"/>\n    </linearGradient>\n\n    <!-- Silk / cloud mist blooms -->\n    <radialGradient id="mistWhite" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.95"/>\n      <stop offset="55%" stop-color="#fff7fb" stop-opacity="0.58"/>\n      <stop offset="100%" stop-color="#fdf2f8" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="mistPink" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#f9a8d4" stop-opacity="0.62"/>\n      <stop offset="55%" stop-color="#fbcfe8" stop-opacity="0.34"/>\n      <stop offset="100%" stop-color="#fce7f3" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="mistLavender" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#a78bfa" stop-opacity="0.52"/>\n      <stop offset="55%" stop-color="#c4b5fd" stop-opacity="0.30"/>\n      <stop offset="100%" stop-color="#ede9fe" stop-opacity="0"/>\n    </radialGradient>\n    <radialGradient id="mistAqua" cx="50%" cy="50%" r="50%">\n      <stop offset="0%" stop-color="#7dd3fc" stop-opacity="0.68"/>\n      <stop offset="55%" stop-color="#bae6fd" stop-opacity="0.34"/>\n      <stop offset="100%" stop-color="#e0f2fe" stop-opacity="0"/>\n    </radialGradient>\n\n    <!-- Crystal-clear translucent glass fill -->\n    <linearGradient id="crystalFill" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.62"/>\n      <stop offset="48%" stop-color="#f5f3ff" stop-opacity="0.34"/>\n      <stop offset="100%" stop-color="#e0f2fe" stop-opacity="0.46"/>\n    </linearGradient>\n\n    <!-- Iridescent holographic glass bevel rim (matches pink/sky/white slab edges) -->\n    <linearGradient id="holoRim" x1="0" y1="0" x2="1" y2="1">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.98"/>\n      <stop offset="28%" stop-color="#bae6fd" stop-opacity="0.88"/>\n      <stop offset="56%" stop-color="#f0abfc" stop-opacity="0.82"/>\n      <stop offset="82%" stop-color="#c4b5fd" stop-opacity="0.85"/>\n      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.96"/>\n    </linearGradient>\n\n    <!-- Subtle moving pearl sheen -->\n    <linearGradient id="pearlSheen" x1="0" y1="0" x2="1" y2="0.2">\n      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>\n      <stop offset="48%" stop-color="#ffffff" stop-opacity="0.34"/>\n      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>\n    </linearGradient>\n\n    <filter id="cloudBlur" x="-30%" y="-30%" width="160%" height="160%">\n      <feGaussianBlur stdDeviation="36"/>\n    </filter>\n    <filter id="slabShadow" x="-10%" y="-10%" width="124%" height="132%">\n      <feDropShadow dx="0" dy="10" stdDeviation="16" flood-color="#7c3aed" flood-opacity="0.14"/>\n    </filter>\n    <clipPath id="cardClip">\n      <rect x="1" y="1" width="1278" height="410" rx="22"/>\n    </clipPath>\n  </defs>\n  <style>\n    @keyframes blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }\n    @keyframes fadeUp { from { opacity: 0.01; transform: translateY(5px); } to { opacity: 1; transform: translateY(0); } }\n    @keyframes cloudDriftA { 0%,100% { transform: translate(0px, 0px); } 50% { transform: translate(30px, -16px); } }\n    @keyframes cloudDriftB { 0%,100% { transform: translate(0px, 0px); } 50% { transform: translate(-26px, 18px); } }\n    @keyframes sheen { 0% { transform: translateX(-520px) skewX(-18deg); } 100% { transform: translateX(1620px) skewX(-18deg); } }\n    .cursor { animation: blink 1.15s steps(1) infinite; }\n    .col { animation: fadeUp 0.6s cubic-bezier(0.22,1,0.36,1) both; }\n    .term-card { animation: fadeUp 0.65s cubic-bezier(0.22,1,0.36,1) 0.14s both; }\n    .cloud-a { animation: cloudDriftA 16s ease-in-out infinite; }\n    .cloud-b { animation: cloudDriftB 19s ease-in-out infinite; }\n    .pearl-sheen { animation: sheen 11s ease-in-out infinite; }\n    @media (prefers-reduced-motion: reduce) {\n      .cursor,.col,.term-card,.cloud-a,.cloud-b,.pearl-sheen { animation: none !important; }\n    }\n  </style>\n\n  <g clip-path="url(#cardClip)">\n    <!-- Pastel iridescent cloud sky -->\n    <rect width="1280" height="412" fill="url(#cloudSky)"/>\n\n    <!-- Soft layered silk/smoke clouds -->\n    <g filter="url(#cloudBlur)">\n      <ellipse class="cloud-a" cx="120" cy="40" rx="340" ry="200" fill="url(#mistWhite)"/>\n      <ellipse class="cloud-b" cx="190" cy="280" rx="330" ry="190" fill="url(#mistPink)"/>\n      <ellipse class="cloud-a" cx="620" cy="360" rx="380" ry="180" fill="url(#mistLavender)"/>\n      <ellipse class="cloud-b" cx="1160" cy="60" rx="340" ry="190" fill="url(#mistAqua)"/>\n      <ellipse class="cloud-a" cx="1020" cy="340" rx="340" ry="200" fill="url(#mistLavender)"/>\n      <ellipse cx="760" cy="140" rx="280" ry="160" fill="url(#mistWhite)" opacity="0.8"/>\n    </g>\n\n    <!-- Delicate curved silk wisps for real cloud depth -->\n    <g fill="none" stroke="#ffffff" stroke-linecap="round" opacity="0.58">\n      <path class="cloud-a" d="M -40 240 C 160 170, 340 280, 560 190 C 780 100, 980 240, 1320 150" stroke-width="26" opacity="0.28"/>\n      <path class="cloud-b" d="M -40 340 C 210 260, 440 370, 690 290 C 920 215, 1110 340, 1320 270" stroke-width="20" opacity="0.26"/>\n    </g>\n\n    <!-- Subtle drifting pearl light sheen -->\n    <rect class="pearl-sheen" x="0" y="-40" width="240" height="500" fill="url(#pearlSheen)"/>\n\n    <!-- Left column: crisp crystal-glass @username pill, deep indigo name, subtitle, unified stats slab -->\n    <g filter="url(#slabShadow)">\n      <rect x="64" y="54" width="146" height="34" rx="17" fill="url(#crystalFill)" stroke="url(#holoRim)" stroke-width="1.6"/>\n      <text x="137" y="76" text-anchor="middle" fill="#1e1b4b" font-size="14" font-weight="700" letter-spacing="0.2" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">@0PeterAdel</text>\n    </g>\n\n    <text x="62" y="170" fill="#1e1b4b" font-size="70" font-weight="800" letter-spacing="-2.4" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Peter Adel</text>\n    <text x="65" y="212" fill="#3b3f66" font-size="19.5" font-weight="500" letter-spacing="0.2" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">\n      AI Engineer<tspan fill="#a855f7" fill-opacity="0.65">  /  </tspan>Open Source<tspan fill="#a855f7" fill-opacity="0.65">  /  </tspan>Research\n    </text>\n\n    <rect x="64" y="242" width="52" height="3" rx="1.5" fill="#7c3aed" fill-opacity="0.72"/>\n    <line x1="124" y1="243.5" x2="776" y2="243.5" stroke="#ffffff" stroke-opacity="0.78" stroke-width="1"/>\n\n    <!-- Unified Crystal Glass Stats Strip -->\n    <g filter="url(#slabShadow)">\n      <rect x="64" y="280" width="712" height="86" rx="16" fill="url(#crystalFill)" stroke="url(#holoRim)" stroke-width="1.8"/>\n      <rect x="66" y="282" width="708" height="82" rx="14" fill="none" stroke="#ffffff" stroke-opacity="0.52" stroke-width="0.8"/>\n    </g>\n    <g class="col" style="animation-delay:0.06s">\n      <g transform="translate(86 300)"><circle cx="8" cy="8" r="2.4" fill="none" stroke="#6d28d9" stroke-width="1.6"/><line x1="1.5" y1="8" x2="5.6" y2="8" stroke="#6d28d9" stroke-width="1.6" stroke-linecap="round"/><line x1="10.4" y1="8" x2="14.5" y2="8" stroke="#6d28d9" stroke-width="1.6" stroke-linecap="round"/></g>\n      <text x="110" y="313" fill="#444872" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Contributions</text>\n      <text x="86" y="348" fill="#1e1b4b" font-size="28" font-weight="800" letter-spacing="-0.6" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">1,715</text>\n    </g>\n    <line x1="242" y1="298" x2="242" y2="348" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.14s">\n      <g transform="translate(264 300)"><circle cx="4.5" cy="4" r="1.8" fill="none" stroke="#2563eb" stroke-width="1.6"/><circle cx="4.5" cy="12" r="1.8" fill="none" stroke="#2563eb" stroke-width="1.6"/><circle cx="11.8" cy="10.5" r="1.8" fill="none" stroke="#2563eb" stroke-width="1.6"/><line x1="4.5" y1="5.8" x2="4.5" y2="10.2" stroke="#2563eb" stroke-width="1.6"/><path d="M4.5 6 C4.5 8.8, 7.6 10.5, 10 10.5" fill="none" stroke="#2563eb" stroke-width="1.6"/></g>\n      <text x="288" y="313" fill="#444872" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Merged PRs</text>\n      <text x="264" y="348" fill="#1e1b4b" font-size="28" font-weight="800" letter-spacing="-0.6" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">208</text>\n    </g>\n    <line x1="420" y1="298" x2="420" y2="348" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.22s">\n      <g transform="translate(442 300)"><path d="M8 1.8 L13.5 5 L13.5 11 L8 14.2 L2.5 11 L2.5 5 Z" fill="none" stroke="#7c3aed" stroke-width="1.5" stroke-linejoin="round"/><path d="M2.5 5 L8 8.2 L13.5 5 M8 8.2 L8 14.2" fill="none" stroke="#7c3aed" stroke-width="1.3" stroke-opacity="0.78"/></g>\n      <text x="466" y="313" fill="#444872" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Public repos</text>\n      <text x="442" y="348" fill="#1e1b4b" font-size="28" font-weight="800" letter-spacing="-0.6" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">44</text>\n    </g>\n    <line x1="598" y1="298" x2="598" y2="348" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n    <g class="col" style="animation-delay:0.30s">\n      <g transform="translate(620 300)"><circle cx="6" cy="5.8" r="2.2" fill="none" stroke="#0284c7" stroke-width="1.5"/><path d="M2 13.2 C2 10.6, 3.8 9.4, 6 9.4 C8.2 9.4, 10 10.6, 10 13.2" fill="none" stroke="#0284c7" stroke-width="1.5" stroke-linecap="round"/><circle cx="11.4" cy="6.4" r="1.7" fill="none" stroke="#0284c7" stroke-width="1.4" stroke-opacity="0.82"/><path d="M10.8 9.5 C12.4 9.7, 13.8 10.8, 14 13" fill="none" stroke="#0284c7" stroke-width="1.4" stroke-linecap="round" stroke-opacity="0.82"/></g>\n      <text x="644" y="313" fill="#444872" font-size="11.5" font-weight="600" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Followers</text>\n      <text x="620" y="348" fill="#1e1b4b" font-size="28" font-weight="800" letter-spacing="-0.6" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">35</text>\n    </g>\n\n    <!-- Right column: Crystal-Clear Iridescent Glass profile.py Slab -->\n    <g class="term-card" filter="url(#slabShadow)">\n      <rect x="828" y="54" width="388" height="312" rx="18" fill="url(#crystalFill)" stroke="url(#holoRim)" stroke-width="1.8"/>\n      <rect x="830" y="56" width="384" height="308" rx="16" fill="none" stroke="#ffffff" stroke-opacity="0.55" stroke-width="0.9"/>\n      <!-- Soft iridescent window dots -->\n      <circle cx="852" cy="76" r="4.4" fill="#f472b6" fill-opacity="0.55"/>\n      <circle cx="868" cy="76" r="4.4" fill="#a78bfa" fill-opacity="0.55"/>\n      <circle cx="884" cy="76" r="4.4" fill="#38bdf8" fill-opacity="0.55"/>\n      <text x="1022" y="80" text-anchor="middle" fill="#444872" font-size="11.5" font-weight="600" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">profile.py</text>\n      <line x1="828" y1="98" x2="1216" y2="98" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n\n      <g font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace" font-size="13.5" font-weight="500">\n        <text x="854" y="132"><tspan fill="#6d28d9" font-weight="700">class</tspan><tspan fill="#1e1b4b" font-weight="700"> PeterAdel</tspan><tspan fill="#64748b">:</tspan></text>\n        <text x="876" y="159"><tspan fill="#312e81">role</tspan><tspan fill="#64748b"> = </tspan><tspan fill="#0284c7">"AI Engineer"</tspan></text>\n        <text x="876" y="186"><tspan fill="#312e81">focus</tspan><tspan fill="#64748b"> = [</tspan></text>\n        <text x="898" y="211"><tspan fill="#0284c7">"Android AI agents"</tspan><tspan fill="#64748b">,</tspan></text>\n        <text x="898" y="236"><tspan fill="#0284c7">"MCP &amp; local tooling"</tspan><tspan fill="#64748b">,</tspan></text>\n        <text x="898" y="261"><tspan fill="#0284c7">"Linux desktop"</tspan><tspan fill="#64748b">,</tspan></text>\n        <text x="876" y="286"><tspan fill="#64748b">]</tspan></text>\n        <text x="876" y="313"><tspan fill="#312e81">paper</tspan><tspan fill="#64748b"> = </tspan><tspan fill="#0f766e">"arXiv:2611.24958"</tspan></text>\n      </g>\n\n      <line x1="828" y1="330" x2="1216" y2="330" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1"/>\n      <text x="854" y="352" fill="#6d28d9" font-size="12" font-weight="700" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">&gt;</text>\n      <text x="872" y="352" fill="#312e81" font-size="12" font-weight="600" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">open_source=True</text>\n      <rect class="cursor" x="994" y="341" width="7" height="14" rx="1" fill="#6d28d9"/>\n    </g>\n  </g>\n\n  <!-- Outer iridescent crystal bevel border -->\n  <rect x="1" y="1" width="1278" height="410" rx="22" fill="none" stroke="url(#holoRim)" stroke-width="2"/>\n</svg>\n'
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

