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
    """Render the animated geometric hero banner SVG with integrated live GitHub stats."""
    import math
    icons = [
        '<circle cx="10" cy="10" r="3" fill="none" stroke="{c}" stroke-width="1.8"/><line x1="2" y1="10" x2="7" y2="10" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/><line x1="13" y1="10" x2="18" y2="10" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>',
        '<circle cx="6" cy="5" r="2.2" fill="none" stroke="{c}" stroke-width="1.7"/><circle cx="6" cy="15" r="2.2" fill="none" stroke="{c}" stroke-width="1.7"/><circle cx="15" cy="13" r="2.2" fill="none" stroke="{c}" stroke-width="1.7"/><line x1="6" y1="7.2" x2="6" y2="12.8" stroke="{c}" stroke-width="1.7"/><path d="M6 7.5 C6 11, 10 13, 12.8 13" fill="none" stroke="{c}" stroke-width="1.7"/>',
        '<path d="M10 2.5 L16.8 6.4 L16.8 13.6 L10 17.5 L3.2 13.6 L3.2 6.4 Z" fill="none" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"/><path d="M3.2 6.4 L10 10.2 L16.8 6.4 M10 10.2 L10 17.5" fill="none" stroke="{c}" stroke-width="1.4" stroke-opacity="0.75"/>',
        '<circle cx="7.5" cy="7.5" r="2.7" fill="none" stroke="{c}" stroke-width="1.7"/><path d="M2.8 16.2 C2.8 13.2, 5.1 11.7, 7.5 11.7 C9.9 11.7, 12.2 13.2, 12.2 16.2" fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/><circle cx="14.2" cy="8.2" r="2.1" fill="none" stroke="{c}" stroke-width="1.5" stroke-opacity="0.85"/><path d="M13 11.8 C15 11.9, 17 13.2, 17.2 15.8" fill="none" stroke="{c}" stroke-width="1.5" stroke-linecap="round" stroke-opacity="0.85"/>',
    ]
    accents = ["#00dffc", "#64acff", "#4d9bff", "#38bdf8"]
    short_labels = ["CONTRIBUTIONS", "MERGED PRS", "PUBLIC REPOS", "FOLLOWERS"]
    cards_svg = []
    for i, (label, value) in enumerate(values[:4]):
        cx = 58 + i * 168
        cy = 278
        c_hex = accents[i]
        short_lbl = short_labels[i] if i < len(short_labels) else escape(label.upper()[:14])
        icon_path = icons[i].format(c=c_hex)
        delay = f"{0.10 + i * 0.12:.2f}s"
        cards_svg.append(
            f'  <g class="stat-tile" style="animation-delay:{delay}">\n'
            f'    <rect x="{cx}" y="{cy}" width="154" height="94" rx="12" fill="#05132d" fill-opacity="0.78" stroke="url(#tileEdge)" stroke-width="1"/>\n'
            f'    <rect x="{cx + 14}" y="{cy}" width="44" height="2.4" rx="1.2" fill="{c_hex}" fill-opacity="0.9"/>\n'
            f'    <g transform="translate({cx + 14} {cy + 15})">{icon_path}</g>\n'
            f'    <text x="{cx + 14}" y="{cy + 63}" fill="#fafcff" font-size="28" font-weight="700" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif" letter-spacing="-0.5">{int(value):,}</text>\n'
            f'    <text x="{cx + 14}" y="{cy + 81}" fill="#c1d7f5" fill-opacity="0.72" font-size="9.8" font-weight="600" letter-spacing="1.1" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">{short_lbl}</text>\n'
            f'  </g>'
        )
    stars = [
        (78, 52, 1.4, 0.0), (242, 34, 1.1, 1.1), (420, 66, 1.6, 0.4),
        (588, 38, 1.2, 2.0), (744, 72, 1.5, 0.9), (832, 30, 1.2, 1.6),
        (1148, 44, 1.7, 0.3), (1216, 118, 1.3, 1.8), (1186, 336, 1.5, 0.7),
        (1090, 382, 1.1, 2.2), (824, 368, 1.4, 1.2), (710, 312, 1.2, 0.5),
        (1232, 260, 1.2, 1.5), (924, 54, 1.4, 2.4), (664, 110, 1.1, 1.0),
    ]
    stars_svg = "\n".join(
        f'  <circle class="star" cx="{x}" cy="{y}" r="{r}" fill="#e6f4ff" style="animation-delay:{d:.1f}s"/>'
        for x, y, r, d in stars
    )
    ticks_svg = []
    for deg in range(0, 360, 12):
        rad = math.radians(deg)
        r1 = 158
        r2 = 166 if deg % 36 == 0 else 162
        x1 = 995 + r1 * math.cos(rad)
        y1 = 205 + r1 * math.sin(rad)
        x2 = 995 + r2 * math.cos(rad)
        y2 = 205 + r2 * math.sin(rad)
        op = "0.48" if deg % 36 == 0 else "0.2"
        ticks_svg.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#00dffc" stroke-width="1.2" opacity="{op}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="420" viewBox="0 0 1280 420" role="img" aria-labelledby="hero-title hero-desc">\n'
        f'  <title id="hero-title">Peter Adel — AI Engineer · Open Source · Research</title>\n'
        f'  <desc id="hero-desc">Animated geometric GitHub profile banner with live GitHub statistics for @{escape(USERNAME)}.</desc>\n'
        '  <defs>\n'
        '    <radialGradient id="sky" cx="77%" cy="49%" r="60%"><stop offset="0%" stop-color="#0b2452"/><stop offset="48%" stop-color="#06132c"/><stop offset="100%" stop-color="#010511"/></radialGradient>\n'
        '    <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%"><stop offset="0%" stop-color="#00dffc" stop-opacity="0.55"/><stop offset="38%" stop-color="#236ce8" stop-opacity="0.28"/><stop offset="100%" stop-color="#010511" stop-opacity="0"/></radialGradient>\n'
        '    <linearGradient id="frameEdge" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#236ce8" stop-opacity="0.72"/><stop offset="45%" stop-color="#00dffc" stop-opacity="0.52"/><stop offset="100%" stop-color="#2151aa" stop-opacity="0.72"/></linearGradient>\n'
        '    <linearGradient id="tileEdge" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#00dffc" stop-opacity="0.38"/><stop offset="55%" stop-color="#236ce8" stop-opacity="0.22"/><stop offset="100%" stop-color="#2151aa" stop-opacity="0.4"/></linearGradient>\n'
        '    <linearGradient id="orbitBlue" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#236ce8"/><stop offset="50%" stop-color="#64acff"/><stop offset="100%" stop-color="#00dffc"/></linearGradient>\n'
        '    <linearGradient id="dividerGrad" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#00dffc" stop-opacity="0.9"/><stop offset="55%" stop-color="#236ce8" stop-opacity="0.55"/><stop offset="100%" stop-color="#236ce8" stop-opacity="0"/></linearGradient>\n'
        '    <linearGradient id="gridFadeGrad" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.16"/><stop offset="65%" stop-color="#ffffff" stop-opacity="0.45"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0.12"/></linearGradient>\n'
        '    <pattern id="bpGrid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M 32 0 L 0 0 0 32" fill="none" stroke="#236ce8" stroke-width="0.6" stroke-opacity="0.26"/></pattern>\n'
        '    <mask id="gridMask"><rect width="1280" height="420" fill="url(#gridFadeGrad)"/></mask>\n'
        '    <clipPath id="outerClip"><rect x="1" y="1" width="1278" height="418" rx="20"/></clipPath>\n'
        '    <filter id="glowSoft" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="3.2" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter>\n'
        '    <path id="satPath1" d="M 755 205 A 240 68 0 1 1 1235 205 A 240 68 0 1 1 755 205"/>\n'
        '    <path id="satPath2" d="M 815 205 A 180 54 0 1 1 1175 205 A 180 54 0 1 1 815 205"/>\n'
        '    <path id="satPath3" d="M 870 205 A 125 38 0 1 1 1120 205 A 125 38 0 1 1 870 205"/>\n'
        '  </defs>\n'
        '  <style>\n'
        '    @keyframes flow { to { stroke-dashoffset: -480; } }\n'
        '    @keyframes flowRev { to { stroke-dashoffset: 480; } }\n'
        '    @keyframes spinSlow { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }\n'
        '    @keyframes spinRev { from { transform: rotate(360deg); } to { transform: rotate(0deg); } }\n'
        '    @keyframes pulseCore { 0%,100% { opacity: 0.72; transform: scale(1); } 50% { opacity: 1; transform: scale(1.08); } }\n'
        '    @keyframes pulseDot { 0%,100% { opacity: 0.5; transform: scale(0.9); } 50% { opacity: 1; transform: scale(1.25); } }\n'
        '    @keyframes twinkle { 0%,100% { opacity: 0.25; } 50% { opacity: 0.92; } }\n'
        '    @keyframes floatIn { from { opacity: 0.01; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }\n'
        '    @keyframes scan { 0% { transform: translateX(0px); opacity: 0; } 12% { opacity: 0.95; } 85% { opacity: 0.95; } 100% { transform: translateX(520px); opacity: 0; } }\n'
        '    .flow { animation: flow 10s linear infinite; }\n'
        '    .flow-rev { animation: flowRev 14s linear infinite; }\n'
        '    .spin-slow { transform-origin: 995px 205px; animation: spinSlow 46s linear infinite; }\n'
        '    .spin-rev { transform-origin: 995px 205px; animation: spinRev 38s linear infinite; }\n'
        '    .pulse-core { transform-origin: 995px 205px; animation: pulseCore 4.8s ease-in-out infinite; }\n'
        '    .pulse-dot { transform-origin: 76px 76px; animation: pulseDot 2.2s ease-in-out infinite; }\n'
        '    .star { animation: twinkle 3.6s ease-in-out infinite; }\n'
        '    .stat-tile { animation: floatIn 0.75s cubic-bezier(0.22,1,0.36,1) both; }\n'
        '    .scan-blip { animation: scan 4.8s ease-in-out infinite; }\n'
        '    @media (prefers-reduced-motion: reduce) { .flow,.flow-rev,.spin-slow,.spin-rev,.pulse-core,.pulse-dot,.star,.stat-tile,.scan-blip { animation: none !important; } }\n'
        '  </style>\n'
        '  <g clip-path="url(#outerClip)">\n'
        '    <rect width="1280" height="420" fill="url(#sky)"/>\n'
        '    <rect width="1280" height="420" fill="url(#bpGrid)" mask="url(#gridMask)"/>\n'
        '    <circle class="pulse-core" cx="995" cy="205" r="245" fill="url(#coreGlow)"/>\n'
        + stars_svg + '\n'
        '    <g stroke="#00dffc" stroke-opacity="0.38" stroke-width="1.5" fill="none"><path d="M 24 44 L 24 24 L 44 24"/><path d="M 1236 24 L 1256 24 L 1256 44"/><path d="M 24 376 L 24 396 L 44 396"/><path d="M 1236 396 L 1256 396 L 1256 376"/></g>\n'
        f'    <g class="spin-slow">{"".join(ticks_svg)}</g>\n'
        '    <g class="spin-rev" opacity="0.24"><polygon points="995,98 1087,151 1087,259 995,312 903,259 903,151" fill="none" stroke="#64acff" stroke-width="1.2"/><polygon points="995,126 1063,165 1063,245 995,284 927,245 927,165" fill="none" stroke="#00dffc" stroke-width="0.9" stroke-dasharray="4 4"/></g>\n'
        '    <g transform="rotate(-21 995 205)" fill="none"><ellipse cx="995" cy="205" rx="240" ry="68" stroke="url(#orbitBlue)" stroke-width="2.2" stroke-dasharray="14 8" opacity="0.72" class="flow"/><ellipse cx="995" cy="205" rx="240" ry="68" stroke="#00dffc" stroke-width="1.4" stroke-dasharray="28 220" opacity="0.95" filter="url(#glowSoft)" class="flow"/><circle r="4.6" fill="#f1fbff" filter="url(#glowSoft)"><animateMotion dur="9s" repeatCount="indefinite"><mpath href="#satPath1"/></animateMotion></circle></g>\n'
        '    <g transform="rotate(15 995 205)" fill="none"><ellipse cx="995" cy="205" rx="180" ry="54" stroke="#4d9bff" stroke-width="1.8" stroke-dasharray="8 7" opacity="0.65" class="flow-rev"/><circle r="3.8" fill="#00dffc" filter="url(#glowSoft)"><animateMotion dur="7.5s" repeatCount="indefinite"><mpath href="#satPath2"/></animateMotion></circle></g>\n'
        '    <g transform="rotate(-5 995 205)" fill="none"><ellipse cx="995" cy="205" rx="125" ry="38" stroke="#00dffc" stroke-width="1.4" stroke-dasharray="5 5" opacity="0.55" class="flow"/><circle r="3" fill="#64acff" filter="url(#glowSoft)"><animateMotion dur="5.8s" repeatCount="indefinite"><mpath href="#satPath3"/></animateMotion></circle></g>\n'
        '    <g transform="translate(995 205)"><circle r="18" fill="#06132c" stroke="#00dffc" stroke-width="1.4" stroke-opacity="0.75"/><polygon points="0,-10 9,0 0,10 -9,0" fill="#00dffc" opacity="0.9" filter="url(#glowSoft)"/><circle r="3.2" fill="#fafcff"/></g>\n'
        '    <g>\n'
        '      <rect x="58" y="62" width="218" height="28" rx="14" fill="#092870" fill-opacity="0.52" stroke="#236ce8" stroke-opacity="0.55" stroke-width="1"/>\n'
        '      <circle class="pulse-dot" cx="76" cy="76" r="4" fill="#00dffc" filter="url(#glowSoft)"/>\n'
        f'      <text x="90" y="80" fill="#c1d7f5" font-size="11" font-weight="600" letter-spacing="1.6" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">@{escape(USERNAME.upper())} · EGYPT</text>\n'
        '      <text x="56" y="168" fill="#fafcff" font-size="68" font-weight="800" letter-spacing="-1.8" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">Peter Adel</text>\n'
        '      <rect x="412" y="152" width="11" height="11" rx="2.5" fill="#00dffc" transform="rotate(45 417.5 157.5)" filter="url(#glowSoft)"/>\n'
        '      <text x="59" y="206" fill="#c1d7f5" font-size="20.5" font-weight="500" letter-spacing="0.4" font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Inter,Helvetica,Arial,sans-serif">AI Engineer<tspan fill="#00dffc">  ·  </tspan>Open Source<tspan fill="#00dffc">  ·  </tspan>Research</text>\n'
        '      <rect x="58" y="236" width="540" height="1.6" fill="url(#dividerGrad)"/>\n'
        '      <rect class="scan-blip" x="58" y="234.8" width="46" height="4" rx="2" fill="#00dffc" filter="url(#glowSoft)"/>\n'
        '    </g>\n'
        + "\n".join(cards_svg) + '\n'
        '    <text x="1222" y="394" text-anchor="end" fill="#64acff" fill-opacity="0.52" font-size="9.5" font-weight="600" letter-spacing="1.4" font-family="ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace">LIVE STATS · AUTO-SYNCED VIA GITHUB ACTIONS</text>\n'
        '  </g>\n'
        '  <rect x="1" y="1" width="1278" height="418" rx="20" fill="none" stroke="url(#frameEdge)" stroke-width="1.3"/>\n'
        '</svg>\n'
    )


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

