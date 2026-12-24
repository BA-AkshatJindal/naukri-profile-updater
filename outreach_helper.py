"""
outreach_helper.py
==================
Phase 5 conversion helper:
  1. Cleans and re-sorts logs/external_shortlist.md to drop stale listings
     older than max_age_days (parsed from Naukri's DDMMYY job ID prefix).
  2. Builds logs/daily_outreach.md with:
       - Track classification (Product / Technical BA / AI-FDE)
       - Recommended resume angle per role
       - Ready-to-copy 3-line LinkedIn referral / hiring-manager messages
       - Historical application track breakdown from .applied_jobs.json
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path


def extract_job_id_and_date(url: str) -> tuple[str, str]:
    m = re.search(r"-(\d{6,})(?:\?|\)|$)", url or "")
    if not m:
        return "", ""
    job_id = m.group(1)
    dm = re.match(r"^(\d{2})(\d{2})(\d{2})\d{4,}$", job_id)
    if not dm:
        return job_id, ""
    dd, mm, yy = int(dm.group(1)), int(dm.group(2)), 2000 + int(dm.group(3))
    try:
        return job_id, datetime(yy, mm, dd).strftime("%Y-%m-%d")
    except ValueError:
        return job_id, ""


def classify_track(title: str) -> tuple[str, str, str]:
    """Returns (track_name, resume_focus, one_line_hook)."""
    tl = (title or "").lower()
    if any(k in tl for k in ["forward deployed", "ai engineer", "genai", "generative ai", "agentic", "llm", "ai solutions", "ml"]):
        return (
            "AI / Forward Deployed",
            "GenAI & FDE Resume (Python, LLMs, RAG, Agentic AI, Claude Code, Azure, React)",
            "I've shipped production LLM/agentic AI workflows (including US Healthcare RCM triage automation cutting manual effort ~30%) using Python, SQL, RAG, and Azure.",
        )
    if any(k in tl for k in ["technical business", "business analyst", "product owner", "functional analyst", "solutions"]):
        return (
            "Technical BA / Product Owner",
            "Technical BA / PO Resume (PRDs, BRDs, Jira, BPMN, UAT, SQL, APIs, AI Workflows)",
            "Over 3 years I've owned PRDs/BRDs, user stories, UAT, and end-to-end delivery across SaaS, FinTech, and Healthcare RCM — plus hands-on SQL, Python, and AI workflows.",
        )
    return (
        "Product Analyst / APM",
        "Product Analyst / APM Resume (Product Metrics, SQL, PRDs, User Flows, AI Features)",
        "I bring 3 years across product discovery, PRDs, SQL/analytics, and shipping live SaaS & AI-assisted products end-to-end — currently serving notice for immediate onboarding.",
    )


def clean_external_shortlist(shortlist_path: Path, max_age_days: int = 90) -> list[dict]:
    """Filters out stale listings & rewrites shortlist sorted by (score desc, posted desc)."""
    if not shortlist_path.exists():
        return []
    now = datetime.now()
    seen_ids: set[str] = set()
    kept: list[dict] = []

    for line in shortlist_path.read_text(encoding="utf-8").splitlines():
        if not (line.startswith("| 20") and "[Open](" in line):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 7:
            continue
        raw_date, score_s, exp_s, company, title, link_md = parts[1:7]
        url_m = re.search(r"\((https?://[^)]+)\)", link_md)
        url = url_m.group(1) if url_m else ""
        job_id, posted_date = extract_job_id_and_date(url)
        if job_id and job_id in seen_ids:
            continue
        if posted_date:
            try:
                if (now - datetime.strptime(posted_date, "%Y-%m-%d")).days > max_age_days:
                    continue
            except ValueError:
                pass
        if job_id:
            seen_ids.add(job_id)
        score = int(score_s) if score_s.isdigit() else 0
        kept.append(
            {
                "posted": posted_date or raw_date,
                "score": score,
                "exp": exp_s,
                "company": company,
                "title": title,
                "url": url,
                "job_id": job_id,
            }
        )

    kept.sort(key=lambda r: r["posted"], reverse=True)
    kept.sort(key=lambda r: r["score"], reverse=True)

    header = (
        "# External Product-Company Shortlist\n\n"
        f"Fresh roles (≤ {max_age_days} days old) that redirect to **Apply on company site** — sorted by **Score desc, Posted desc**.\n\n"
        "| Posted | Score | Exp | Company | Title | Link |\n"
        "|---|---:|---|---|---|---|\n"
    )
    rows = [
        f"| {r['posted']} | {r['score']} | {r['exp']} | {r['company']} | {r['title']} | [Open]({r['url']}) |"
        for r in kept
    ]
    shortlist_path.write_text(header + ("\n".join(rows) + "\n" if rows else ""), encoding="utf-8")
    return kept


def generate_outreach_pack(base_dir: Path, max_age_days: int = 90, top_n: int = 10) -> Path:
    shortlist_path = base_dir / "logs" / "external_shortlist.md"
    out_path = base_dir / "logs" / "daily_outreach.md"
    kept = clean_external_shortlist(shortlist_path, max_age_days=max_age_days)

    # Historical pipeline breakdown
    applied_stats_lines: list[str] = []
    applied_file = base_dir / ".applied_jobs.json"
    if applied_file.exists():
        try:
            hist = json.loads(applied_file.read_text(encoding="utf-8")).get("history", [])
            tracks = Counter(classify_track(j.get("title", ""))[0] for j in hist)
            applied_stats_lines.append(f"- **Total tracked applications:** `{len(hist)}`")
            for track, cnt in tracks.most_common():
                applied_stats_lines.append(f"  - {track}: `{cnt}`")
        except Exception:
            pass

    lines = [
        f"# Daily Product-Company Outreach Pack — {datetime.now().strftime('%Y-%m-%d')}",
        "",
        "## Pipeline Snapshot",
        *(applied_stats_lines or ["- No historical applications found."]),
        f"- **Fresh external product-company roles saved:** `{len(kept)}` (showing top `{min(top_n, len(kept))}` below)",
        "",
        "## How to Use (10–15 min/day)",
        "1. Open the top 3–5 links below and apply directly on the company career page.",
        "2. On LinkedIn, search `<Company> <Role/PM/Engineering Manager>` and send the short note below to 2 people.",
        "",
        "---",
        "",
    ]

    for idx, r in enumerate(kept[:top_n], 1):
        track, resume_focus, hook = classify_track(r["title"])
        lines.extend(
            [
                f"### {idx}. {r['company']} — {r['title']} (`{r['score']}/100` | `{r['exp']}` | Posted `{r['posted']}`)",
                f"- **Link:** [Open job listing]({r['url']})",
                f"- **Track:** {track}",
                f"- **Best resume angle:** {resume_focus}",
                "- **Ready-to-send LinkedIn note:**",
                "  > Hi [Name], I noticed the **"
                + r["title"]
                + "** opening at **"
                + r["company"]
                + "** (Job ID: `"
                + (r["job_id"] or "on careers page")
                + "`). "
                + hook
                + " Would really appreciate a quick referral or pointer to the hiring manager if this fits your team — happy to share my resume!",
                "",
            ]
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    base = Path(__file__).parent.resolve()
    out = generate_outreach_pack(base)
    print(f"Generated {out}")
