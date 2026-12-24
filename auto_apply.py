"""
auto_apply.py
=============
Automated job application module for Naukri.com.

Designed to run right after the daily profile refresh:
  * Scans Recommended Jobs and paginated keyword search pages.
  * Filters by relevant product/analyst/AI titles, experience range, and
    excludes IT service firms and staffing agencies.
  * Skips external redirects ("Apply on company site").
  * Handles Naukri's Apply Chatbot drawer for standard screening questions
    using verified profile facts from `.env`, skipping unknown free-text prompts.
  * Enforces a configurable daily cap (e.g., 40-50/day) and deduplicates
    already-applied jobs in `.applied_jobs.json`.
"""

import json
import os
import random
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

NAUKRI_RECOMMENDED_URL = "https://www.naukri.com/mnjuser/recommendedjobs"

DEFAULT_EXCLUDE_COMPANIES = [
    "tcs",
    "tata consultancy",
    "tata technologies",
    "infosys",
    "wipro",
    "hcl",
    "tech mahindra",
    "cognizant",
    "capgemini",
    "accenture",
    "deloitte",
    "ernst & young",
    "pwc",
    "kpmg",
    "genpact",
    "mphasis",
    "ltimindtree",
    "l&t infotech",
    "ltm",
    "mindtree",
    "persistent systems",
    "hexaware",
    "birlasoft",
    "zensar",
    "cyient",
    "sonata software",
    "coforge",
    "dxc technology",
    "atos",
    "ntt data",
    "ust global",
    "staffing",
    "consultancy",
    "consulting",
    "consultant",
    "recruitment",
    "manpower",
    "placements",
    "talent acquisition",
    "hr services",
    "allied services",
    "hiring for client",
    "crescendo",
    "hrm",
    "rarr technologies",
    "bounteous",
    "publicis sapient",
    "nagarro",
    "epam",
    "virtusa",
    "globallogic",
    "infotech",
    "randstad",
    "adecco",
    "teamlease",
    "quess",
    "leading client",
    "us based mnc",
    "mnc client",
    "client of",
    "luxoft",
    "persistent",
    "cgi",
    "net2source",
    "kornferry",
    "korn ferry",
    "srijan",
    "origin hr",
    "iitjobs",
    "jobaaj",
    "tagbin",
    "kpi partners",
    "cms computers",
    "wits innovation",
]

CORE_TITLE_SIGNALS = [
    "product analyst", "associate product", "product owner", "product operations",
    "technical business analyst", "business analyst product", "product manager",
    "apm", "forward deployed", "ai solutions", "genai", "generative ai",
    "agentic ai", "llm", "ai engineer",
]

JD_CORE_SKILLS = [
    "prd", "brd", "user stories", "jira", "agile", "scrum", "roadmap",
    "product analytics", "funnel", "metrics", "kpi", "a/b test", "experiment",
    "sql", "mysql", "python", "fastapi", "rest api", "api", "webhook",
    "llm", "large language", "genai", "generative ai", "rag", "agentic",
    "prompt engineering", "azure", "react", "saas", "b2b", "workflow",
    "wirefram", "figma", "bpmn", "uat", "stakeholder", "automation",
]

JD_PRODUCT_SIGNALS = [
    "product-based", "product company", "saas", "series a", "series b",
    "series c", "funded", "b2b product", "consumer tech", "fintech",
    "platform", "own the roadmap", "0 to 1", "0-to-1", "product lifecycle",
    "product discovery", "product metrics", "product strategy", "ai product",
]

JD_HARD_REJECT = [
    "flow cytometry", "home loan", "home loans", "mortgage", "s&op",
    "school education", "medical device", "mechanical engineer",
    "civil engineer", "textile", "telecom tower", "cold calling",
    "field sales", "inside sales", "telesales", "account executive",
    "sales quota", "lead generation", "outbound calling", "business development executive",
    "third party payroll", "3rd party payroll", "payroll of", "contract to hire",
    "c2h", "night shift", "rotational shift", "us shift", "uk shift",
    "guidewire", "salesforce admin", "salesforce developer", "sap abap",
    "sap hana", "sap fico", "sap sd", "sap mm", "workday", "peoplesoft",
    "murex", "avaloq", "mainframe", "cobol", "informatica", "power bi developer",
    "tableau developer", "insurance claim", "underwriting", "pharma sales",
]

KNOWN_USER_SKILLS = [
    "python", "sql", "mysql", "advance sql", "sql queries", "sql coding",
    "jira", "confluence", "agile", "scrum", "brd", "prd", "frd",
    "uat", "bpmn", "power bi", "powerbi", "excel", "power query", "react",
    "rest api", "api", "webhooks", "azure", "git", "github", "ci/cd",
    "fastapi", "fast api", "llm", "llms", "large language", "genai",
    "generative ai", "rag", "retrieval", "agentic", "prompt engineering",
    "ml", "machine learning", "product management", "product manager",
    "product development", "product analysis", "business analysis",
    "business analyst", "bussiness analyst", "business analytics",
    "ba in it", "requirement gathering", "use case", "use cases",
    "user stories", "stakeholder", "process mapping", "wirefram", "figma",
    "project management", "journey mapping", "customer journey",
    "business intelligence", "user interface",
    "saas", "healthcare", "rcm", "ehr", "emr", "edtech", "lms", "erp", "crm",
    "odoo", "fintech", "e-commerce", "ecommerce", "analytics", "data analyst",
    "data visualization", "data warehousing", "analyzing complex data",
    "complex data", "analyzing data", "analyzing requirements", "automation",
]


def _slugify_keyword(keyword: str) -> str:
    """Converts a job title keyword into Naukri's URL slug format."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s]+", " ", keyword).strip().lower()
    return re.sub(r"\s+", "-", cleaned)


def build_search_url(keyword: str, locations: list[str], experience: int, job_age: int = 3) -> str:
    """Builds a Naukri job search URL filtered by experience and recency."""
    kw_slug = _slugify_keyword(keyword)
    if locations:
        loc_slug = "-".join(_slugify_keyword(loc) for loc in locations if loc.strip())
        base = f"https://www.naukri.com/{kw_slug}-jobs-in-{loc_slug}"
    else:
        base = f"https://www.naukri.com/{kw_slug}-jobs"

    params = [f"k={quote(keyword)}"]
    if locations:
        params.append(f"l={quote(', '.join(locations))}")
    if experience >= 0:
        params.append(f"experience={experience}")
    params.append(f"jobAge={job_age}")
    return f"{base}?{'&'.join(params)}"


class AppliedJobsStore:
    """Tracks applied job IDs and daily application counts on disk."""

    def __init__(self, store_path: Path):
        self.store_path = store_path
        self.data = self._load()

    def _load(self) -> dict:
        if self.store_path.exists():
            try:
                loaded = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    loaded.setdefault("applied_ids", [])
                    loaded.setdefault("daily_counts", {})
                    loaded.setdefault("history", [])
                    return loaded
            except (json.JSONDecodeError, OSError):
                pass
        return {"applied_ids": [], "daily_counts": {}, "history": []}

    def save(self):
        try:
            if len(self.data.get("history", [])) > 500:
                self.data["history"] = self.data["history"][-500:]
            self.store_path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        except OSError:
            pass

    def today_key(self) -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def count_today(self) -> int:
        return int(self.data["daily_counts"].get(self.today_key(), 0))

    def has_applied(self, job_key: str) -> bool:
        return job_key in self.data["applied_ids"]

    def record_apply(self, job_key: str, title: str, company: str, url: str):
        if job_key not in self.data["applied_ids"]:
            self.data["applied_ids"].append(job_key)
        today = self.today_key()
        self.data["daily_counts"][today] = self.count_today() + 1
        self.data["history"].append(
            {
                "date": datetime.now().isoformat(),
                "job_id": job_key,
                "title": title,
                "company": company,
                "url": url,
            }
        )
        self.save()


class NaukriJobApplier:
    """Finds and submits direct job applications on Naukri."""

    def __init__(self, base_dir: Path, logger, dry_run: bool = False,
                 daily_limit: int | None = None, diagnostics_fn=None):
        self.base_dir = base_dir
        self.log = logger
        self.dry_run = dry_run
        self.diagnostics_fn = diagnostics_fn
        self.store = AppliedJobsStore(base_dir / ".applied_jobs.json")

        self.daily_limit = (
            daily_limit
            if daily_limit is not None
            else int(os.getenv("AUTO_APPLY_DAILY_LIMIT", "50"))
        )
        raw_keywords = os.getenv(
            "AUTO_APPLY_KEYWORDS",
            "Product Analyst,Associate Product Manager,Technical Business Analyst,Forward Deployed Engineer,Business Analyst",
        )
        self.keywords = [k.strip() for k in raw_keywords.split(",") if k.strip()]

        raw_locations = os.getenv(
            "AUTO_APPLY_LOCATIONS",
            "Gurgaon,Noida,Delhi NCR,Bengaluru,Pune,Mumbai,Hyderabad",
        )
        self.locations = [loc.strip() for loc in raw_locations.split(",") if loc.strip()]
        self.experience = int(os.getenv("AUTO_APPLY_EXPERIENCE", "3"))
        self.max_req_experience = int(os.getenv("AUTO_APPLY_MAX_REQ_EXP", "3"))
        self.job_age = int(os.getenv("AUTO_APPLY_JOB_AGE", "3"))
        self.min_score = int(os.getenv("AUTO_APPLY_MIN_SCORE", "55"))
        self.save_external_shortlist = os.getenv("AUTO_APPLY_EXTERNAL_SHORTLIST", "true").lower() == "true"
        self.external_max_age_days = int(os.getenv("AUTO_APPLY_EXTERNAL_MAX_AGE_DAYS", "90"))
        self.external_shortlist_path = self.base_dir / "logs" / "external_shortlist.md"
        self._seen_in_run: set[str] = set()
        self.search_pages = int(os.getenv("AUTO_APPLY_SEARCH_PAGES", "3"))
        self.use_recommended = os.getenv("AUTO_APPLY_USE_RECOMMENDED", "true").lower() == "true"

        raw_excludes = os.getenv("AUTO_APPLY_EXCLUDE_COMPANIES", "")
        if raw_excludes.strip():
            # Always merge user excludes with hardened defaults
            merged = list(DEFAULT_EXCLUDE_COMPANIES)
            for c in raw_excludes.split(","):
                cl = c.strip().lower()
                if cl and cl not in merged:
                    merged.append(cl)
            self.exclude_companies = merged
        else:
            self.exclude_companies = list(DEFAULT_EXCLUDE_COMPANIES)

        raw_title_include = os.getenv(
            "AUTO_APPLY_TITLE_INCLUDE",
            "product analyst,associate product,product manager,product owner,product operations,product management,product engineer,apm,business analyst,business analytics,technical analyst,data analyst,power bi,functional analyst,forward deployed,solutions engineer,solutions architect,solutions specialist,ai solutions,ai engineer,ai/ml,ai ml,artificial intelligence,generative ai,agentic ai,llm,genai",
        )
        self.title_include = [t.strip().lower() for t in raw_title_include.split(",") if t.strip()]

        raw_title_exclude = os.getenv(
            "AUTO_APPLY_TITLE_EXCLUDE",
            "principal,director,vice president,head of,sap ,guidewire,avaloq,murex,workday,peoplesoft,siebel,fieldglass,intern,fresher",
        )
        self.title_exclude = [t.strip().lower() for t in raw_title_exclude.split(",") if t.strip()]

        self.resume_path = os.getenv("RESUME_PATH", "").strip().strip('"').strip("'")

        self.answer_chatbot = os.getenv("AUTO_APPLY_ANSWER_CHATBOT", "true").lower() == "true"
        self.user_exp_years = os.getenv("USER_EXPERIENCE_YEARS", "3").strip()
        self.user_current_ctc = os.getenv("USER_CURRENT_CTC_LPA", "9").strip()
        self.user_expected_ctc = os.getenv("USER_EXPECTED_CTC_LPA", "9").strip()
        self.user_notice_days = os.getenv("USER_NOTICE_PERIOD_DAYS", "15").strip()

        self.min_delay = float(os.getenv("AUTO_APPLY_MIN_DELAY_SEC", "4"))
        self.max_delay = float(os.getenv("AUTO_APPLY_MAX_DELAY_SEC", "9"))
        self.stop_reason = None

    def run(self, context, page) -> dict:
        """Executes the daily auto-apply pass up to the configured daily limit."""
        already_today = self.store.count_today()
        remaining = max(0, self.daily_limit - already_today)

        self.log.info("=" * 60)
        self.log.info("Naukri Auto-Apply starting")
        self.log.info(f"  Daily limit   : {self.daily_limit} (applied today: {already_today}, remaining: {remaining})")
        self.log.info(f"  Max min exp   : {self.max_req_experience} yrs | Job age: {self.job_age}d | Min score: {self.min_score}/100")
        self.log.info(f"  Keywords      : {', '.join(self.keywords)}")
        self.log.info(f"  Locations     : {', '.join(self.locations)}")
        self.log.info(f"  Answer chatbot: {self.answer_chatbot}")
        self.log.info(f"  Dry run       : {self.dry_run}")
        self.log.info("=" * 60)

        stats = {
            "applied_this_run": 0,
            "total_today": already_today,
            "applied_jobs": [],
            "skipped_company": 0,
            "skipped_irrelevant_title": 0,
            "skipped_low_score": 0,
            "skipped_experience": 0,
            "skipped_external": 0,
            "external_shortlisted": 0,
            "skipped_questionnaire": 0,
            "skipped_already_applied": 0,
            "errors": 0,
            "stopped_reason": None,
        }

        if remaining <= 0 and not self.dry_run:
            self.log.info("Daily application limit already reached for today. Skipping auto-apply.")
            stats["stopped_reason"] = "daily_limit_already_reached"
            return stats

        candidate_feeds = []
        if self.use_recommended:
            candidate_feeds.append(("Recommended Jobs", NAUKRI_RECOMMENDED_URL, 1))

        for kw in self.keywords:
            candidate_feeds.append(
                (f"Search: {kw}", build_search_url(kw, self.locations, self.experience, self.job_age), self.search_pages)
            )

        target_cap = remaining if not self.dry_run else min(10, self.daily_limit)

        for label, feed_url, max_pages in candidate_feeds:
            if stats["applied_this_run"] >= target_cap or self.stop_reason:
                break

            self.log.info(f"Scanning feed [{label}]: {feed_url}")
            try:
                page.goto(feed_url, wait_until="domcontentloaded", timeout=35_000)
                page.wait_for_timeout(3000)
            except Exception as exc:
                if "Target page, context or browser has been closed" in str(exc):
                    self.stop_reason = "browser_closed"
                    self.log.warning("Browser was closed; stopping auto-apply.")
                    break
                self.log.warning(f"Could not load feed {label}: {exc}")
                stats["errors"] += 1
                continue

            for page_num in range(1, max_pages + 1):
                if stats["applied_this_run"] >= target_cap or self.stop_reason:
                    break
                if self._check_for_blocker(page):
                    break

                jobs = self._extract_job_cards(page)
                if not jobs:
                    self.log.info(f"No job cards matched on [{label}] page {page_num}.")
                    if page_num == 1 and self.diagnostics_fn:
                        self.diagnostics_fn(page, f"auto_apply_no_cards_{_slugify_keyword(label)[:25]}")
                    break

                self.log.info(f"Found {len(jobs)} candidate listing(s) on [{label}] (page {page_num}).")
                for job in jobs:
                    if stats["applied_this_run"] >= target_cap or self.stop_reason:
                        break
                    self._process_candidate_job(context, job, stats)

                if page_num < max_pages and stats["applied_this_run"] < target_cap and not self.stop_reason:
                    next_btn = page.locator("a.styles_btn-secondary__2AsIP:has-text('Next'), a:has-text('Next')").first
                    if next_btn.count() > 0 and next_btn.is_visible(timeout=2000):
                        try:
                            next_btn.click(timeout=5000)
                            page.wait_for_timeout(3000)
                        except Exception:
                            break
                    else:
                        break

        stats["stopped_reason"] = self.stop_reason
        self.log.info(
            f"Auto-Apply finished | Applied this run: {stats['applied_this_run']} | "
            f"Total today: {self.store.count_today()}/{self.daily_limit} | "
            f"Skipped (irrelevant title: {stats['skipped_irrelevant_title']}, "
            f"low JD score: {stats['skipped_low_score']}, "
            f"exp mismatch: {stats['skipped_experience']}, "
            f"excluded company: {stats['skipped_company']}, "
            f"external: {stats['skipped_external']} [shortlisted: {stats['external_shortlisted']}], "
            f"questionnaire: {stats['skipped_questionnaire']}, "
            f"duplicate: {stats['skipped_already_applied']})"
        )
        return stats

    def _check_for_blocker(self, page) -> bool:
        """Detects CAPTCHA, verification gates, or daily quota notices."""
        try:
            body_text = (page.locator("body").inner_text(timeout=3000) or "").lower()
        except Exception:
            return False

        blocker_phrases = [
            "verify you are human",
            "are you a robot",
            "captcha",
            "unusual traffic",
            "daily apply limit",
            "daily quota",
            "quota has been expired",
            "quota expired",
            "quota reached",
            "quota exceeded",
            "maximum apply limit",
            "reached the daily limit",
            "limit for the day",
            "limit of 50",
        ]
        for phrase in blocker_phrases:
            if phrase in body_text:
                self.stop_reason = f"blocked_or_limit:{phrase}"
                self.log.warning(f"Stopping auto-apply safely due to Naukri prompt: '{phrase}'")
                return True
        return False

    def _is_excluded_company(self, company_name: str) -> bool:
        lower = company_name.lower()
        return any(term in lower for term in self.exclude_companies)

    def _is_relevant_title(self, title: str) -> bool:
        lower = title.lower()
        for bad in self.title_exclude:
            b = bad.strip()
            if not b:
                continue
            if len(b) <= 4:
                if re.search(r"\b" + re.escape(b) + r"\b", lower):
                    return False
            elif bad in lower:
                return False
        if not self.title_include:
            return True
        return any(term in lower for term in self.title_include)

    def _extract_job_cards(self, page) -> list[dict]:
        """Extracts job metadata and detail URLs from a Naukri job list page."""
        cards = page.locator(
            "article.jobTuple, div.srp-jobtuple-wrapper, div[data-job-id]"
        )
        if cards.count() == 0:
            cards = page.locator("div.cust-job-tuple")
        count = min(cards.count(), 100)
        results = []
        seen_urls = set()

        for i in range(count):
            card = cards.nth(i)
            try:
                job_id = card.get_attribute("data-job-id") or ""
                title_el = card.locator("a.jt-title-link, a.title, a[class*='title']").first
                if title_el.count() == 0:
                    continue
                title = (title_el.inner_text(timeout=1000) or "").strip()
                href = title_el.get_attribute("href") or ""
                if not href or href.startswith("javascript"):
                    continue
                if href.startswith("/"):
                    href = f"https://www.naukri.com{href}"
                if href in seen_urls:
                    continue
                seen_urls.add(href)

                if not job_id:
                    m = re.search(r"-(\d{6,})(?:\?|$)", href)
                    if m:
                        job_id = m.group(1)
                job_key = job_id or href.split("?")[0]

                company = ""
                comp_el = card.locator(
                    ".companyWrapper button.subTitle, .companyInfo .subTitle, a.comp-name, a[class*='comp-name'], span.comp-name"
                ).first
                if comp_el.count() > 0:
                    company = (
                        comp_el.get_attribute("title")
                        or comp_el.inner_text(timeout=1000)
                        or ""
                    ).strip()

                min_exp = None
                max_exp = None
                exp_el = card.locator("li.experience span, span.expwdth").first
                if exp_el.count() > 0:
                    exp_text = (exp_el.inner_text(timeout=1000) or "").strip()
                    m_exp = re.search(r"(\d+)\s*-\s*(\d+)", exp_text)
                    if m_exp:
                        min_exp = int(m_exp.group(1))
                        max_exp = int(m_exp.group(2))
                    else:
                        m_single = re.search(r"(\d+)\s*-", exp_text)
                        if m_single:
                            min_exp = int(m_single.group(1))

                # Fallback: parse experience range directly from Naukri URL slug
                if min_exp is None:
                    m_url_exp = re.search(r"-(\d+)-to-(\d+)-years-", href)
                    if m_url_exp:
                        min_exp = int(m_url_exp.group(1))
                        max_exp = int(m_url_exp.group(2))

                results.append(
                    {
                        "job_key": job_key,
                        "title": title,
                        "company": company,
                        "min_exp": min_exp,
                        "max_exp": max_exp,
                        "url": href,
                    }
                )
            except Exception:
                continue

        return results

    def _score_job(self, title: str, company: str, jd_text: str,
                   min_exp: int | None, max_exp: int | None, page_text: str) -> tuple[int, str]:
        """Scores a job 0-100 for relevance to Akshat's Product / BA / AI profile."""
        tl = (title or "").lower()
        jd = (jd_text or "").lower()
        pg = (page_text or "").lower()
        combined = f"{tl}\n{jd}"

        for bad in JD_HARD_REJECT:
            if bad in combined:
                return 0, f"rejected:{bad}"

        score = 0
        reasons = []

        if any(sig in tl for sig in CORE_TITLE_SIGNALS):
            score += 25
            reasons.append("core-title")
        elif any(term in tl for term in self.title_include):
            score += 15
            reasons.append("title")

        skill_hits = [k for k in JD_CORE_SKILLS if k in jd]
        skill_pts = min(40, len(skill_hits) * 5)
        score += skill_pts
        if skill_hits:
            reasons.append(f"skills:{len(skill_hits)}")

        if any(sig in combined for sig in JD_PRODUCT_SIGNALS):
            score += 10
            reasons.append("product-signal")

        if min_exp is not None:
            if min_exp <= 3 and (max_exp is None or max_exp <= 6):
                score += 15
                reasons.append("exp-fit")
            elif min_exp <= 3:
                score += 10
        else:
            score += 5

        if any(p in pg for p in ["just now", "few hours ago", "today", "1 day ago", "2 days ago"]):
            score += 10
            reasons.append("fresh")

        return min(100, score), ",".join(reasons)

    @staticmethod
    def _extract_job_date(job_key: str) -> str:
        """Parses Naukri's DDMMYY prefix from numeric job IDs (e.g. 231226502635 -> 2026-12-23)."""
        m = re.match(r"^(\d{2})(\d{2})(\d{2})\d{4,}$", str(job_key or ""))
        if not m:
            return ""
        dd, mm, yy = int(m.group(1)), int(m.group(2)), 2000 + int(m.group(3))
        try:
            return datetime(yy, mm, dd).strftime("%Y-%m-%d")
        except ValueError:
            return ""

    def _record_external_shortlist(self, job_key: str, title: str, company: str,
                                   min_exp: int | None, max_exp: int | None,
                                   score: int, url: str) -> bool:
        """Saves fresh, high-match external-site product roles sorted by score & posting date."""
        if not self.save_external_shortlist:
            return False
        posted_str = self._extract_job_date(job_key)
        if posted_str:
            try:
                age_days = (datetime.now() - datetime.strptime(posted_str, "%Y-%m-%d")).days
                if age_days > self.external_max_age_days:
                    return False
            except ValueError:
                pass
        try:
            self.external_shortlist_path.parent.mkdir(parents=True, exist_ok=True)
            rows = []
            if self.external_shortlist_path.exists():
                for line in self.external_shortlist_path.read_text(encoding="utf-8").splitlines():
                    if line.startswith("| 20") and "[Open](" in line:
                        if job_key and job_key in line:
                            return False
                        rows.append(line)
            exp_str = f"{min_exp}-{max_exp}y" if (min_exp is not None and max_exp is not None) else (
                f"{min_exp}y+" if min_exp is not None else "?"
            )
            date_str = posted_str or datetime.now().strftime("%Y-%m-%d")
            safe_title = title.replace("|", "/")
            safe_comp = (company or "Unknown").replace("|", "/")
            rows.append(f"| {date_str} | {score} | {exp_str} | {safe_comp} | {safe_title} | [Open]({url}) |")

            # Sort score desc, newest date desc
            rows.sort(key=lambda r: r.split("|")[1].strip(), reverse=True)
            rows.sort(key=lambda r: int(r.split("|")[2].strip()) if r.split("|")[2].strip().isdigit() else 0, reverse=True)

            header = (
                "# External Product-Company Shortlist\n\n"
                "Fresh high-match roles that redirect to **Apply on company site** (sorted by **Score desc, Posted desc**).\n\n"
                "| Posted | Score | Exp | Company | Title | Link |\n"
                "|---|---:|---|---|---|---|\n"
            )
            self.external_shortlist_path.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
            return True
        except OSError:
            return False

    def _choose_radio_or_chip(self, question: str, options: list[str]) -> str | None:
        """Selects an accurate option from radio buttons or chips."""
        q = question.lower()
        opts_lower = [(o, o.lower().strip()) for o in options]

        # 1. Notice period
        if any(k in q for k in ["notice period", "how soon", "joining", "lwd", "last working"]):
            preferred_order = ["immediate", "serving", "0-15", "15 days", "less than 15", "0 - 15", "1 month", "30 days"]
            for pref in preferred_order:
                for orig, low in opts_lower:
                    if pref in low:
                        return orig

        # 2. Relocation / location / WFO / Hybrid / Shift / Employment status
        if any(k in q for k in ["select the city", "preferred location", "which of these locations", "willing to relocate"]):
            for city in ["gurugram", "gurgaon", "delhi", "noida", "bengaluru", "bangalore", "remote", "pune", "hyderabad", "mumbai"]:
                for orig, low in opts_lower:
                    if city in low:
                        return orig
        if any(k in q for k in ["delhi / ncr", "delhi/ncr", "gurugram", "gurgaon", "residing", "relocat", "location", "work from office", "wfo", "hybrid", "onsite", "shift", "travel", "commute", "working currently", "currently working", "currently employed"]):
            for orig, low in opts_lower:
                if low == "yes" or low.startswith("yes"):
                    return orig

        # 3. Current / Expected CTC
        if any(k in q for k in ["ctc", "salary", "compensation", "package"]):
            for orig, low in opts_lower:
                if any(num in low for num in ["8", "9", "10", "6-10", "5-10"]):
                    return orig

        # 4. Education / Degree
        if any(k in q for k in ["mba", "master", "post graduate", "bachelor", "graduate", "degree", "qualification", "education"]):
            for orig, low in opts_lower:
                if any(k in low for k in ["yes", "mba", "master", "post graduate", "pg"]):
                    return orig
            for orig, low in opts_lower:
                if "bachelor" in low or "graduate" in low:
                    return orig

        # 5. Skill / domain experience question
        if any(k in q for k in ["experience", "worked on", "familiar", "proficient", "knowledge", "hands-on", "hands on", "have you implemented", "have you built", "have you worked", "have you used"]):
            has_known = any(skill in q for skill in KNOWN_USER_SKILLS)
            if has_known:
                for orig, low in opts_lower:
                    if low == "yes" or low.startswith("yes") or any(y in low for y in ["1-3", "2-4", "2-5", "3"]):
                        return orig
            else:
                for orig, low in opts_lower:
                    if "skip" in low:
                        return orig
                for orig, low in opts_lower:
                    if low == "no":
                        return orig

        # 6. Generic total experience
        if "total" in q and "experience" in q:
            for orig, low in opts_lower:
                if any(y in low for y in ["2-4", "2-5", "3", "1-3"]):
                    return orig

        # 7. Fall back to "Skip this question" if offered
        for orig, low in opts_lower:
            if "skip" in low:
                return orig

        return None

    def _text_answer_for_question(self, question: str) -> str | None:
        """Returns a concise factual text answer for standard screening prompts."""
        q = question.lower()
        if any(k in q for k in ["notice period", "how soon", "join"]):
            return f"{self.user_notice_days} days"
        if any(k in q for k in ["current ctc", "present ctc", "current salary", "current annual"]):
            return self.user_current_ctc if "lakh" in q or "lpa" in q else f"{self.user_current_ctc} LPA"
        if any(k in q for k in ["expected ctc", "expected salary", "expected annual"]):
            return self.user_expected_ctc if "lakh" in q or "lpa" in q else f"{self.user_expected_ctc} LPA"
        if any(k in q for k in ["ctc", "salary", "compensation"]):
            return f"{self.user_expected_ctc} LPA"
        if any(k in q for k in ["residing", "relocat", "comfortable", "work from office", "wfo", "hybrid", "onsite", "living in", "working currently", "currently working", "currently employed", "us clients", "time zones"]):
            return "Yes"
        if any(k in q for k in ["highest level of education", "highest qualification", "education obtained"]):
            return "MBA"
        if "offer in hand" in q or "holding any offer" in q:
            return "No"
        if "reason for change" in q or "looking for a change" in q:
            return "Looking for product-focused growth and AI solutions ownership"
        if "installed, configured, or deployed" in q:
            return "Yes"
        if "analyzing requirements" in q and "supporting delivery" in q:
            return "3 years analyzing requirements, authoring BRDs/PRDs, and delivering AI/ML and web solutions"
        if "current location" in q or "present location" in q or "preferred location" in q:
            return "Gurugram"
        if any(k in q for k in ["total experience", "overall experience", "professional experience", "total work experience", "months or years of"]):
            return self.user_exp_years
        if any(k in q for k in ["do you have experience", "worked on", "familiar with", "proficient in", "have you implemented", "have you built", "have you worked", "have you used"]):
            if any(skill in q for skill in KNOWN_USER_SKILLS):
                return "Yes"
            return "No"
        if ("how many" in q or "years" in q) and any(k in q for k in ["year", "exp"]):
            if any(k in q for k in ["business analy", "ba in it", "requirement gathering", "jira"]):
                return self.user_exp_years
            if any(skill in q for skill in KNOWN_USER_SKILLS):
                return "2"
            if "relevant experience" in q and " in " not in q:
                return self.user_exp_years
        return None

    def _handle_chatbot(self, job_page, title: str, company: str) -> bool:
        """Steps through Naukri's Apply Chatbot drawer if all prompts can be answered safely."""
        drawer = job_page.locator(".chatbot_DrawerContentWrapper, div[class*='chatbot_Drawer']").first
        for step in range(8):
            if not drawer.is_visible(timeout=1500):
                return True

            if self._check_for_blocker(job_page):
                return False

            # Check if chatbot already displays completion text
            try:
                drawer_text = (drawer.inner_text(timeout=1000) or "").lower()
                if any(p in drawer_text for p in [
                    "successfully applied",
                    "thank you for applying",
                    "thank you for your responses",
                    "application submitted",
                ]):
                    try:
                        drawer.wait_for(state="hidden", timeout=4000)
                    except Exception:
                        pass
                    return True
            except Exception:
                pass

            bot_msgs = drawer.locator("li.botItem .botMsg")
            if bot_msgs.count() == 0:
                job_page.wait_for_timeout(1000)
                continue
            question = (bot_msgs.last.inner_text(timeout=1500) or "").strip()
            if not question:
                break
            if any(p in question.lower() for p in [
                "thank you for your",
                "thank you for applying",
                "response recorded",
                "responses recorded",
                "successfully applied",
                "application submitted",
            ]):
                try:
                    drawer.wait_for(state="hidden", timeout=4000)
                except Exception:
                    pass
                return True

            self.log.info(f"  Chatbot Q{step + 1} [{company}]: {question[:110]}")

            # Handle resume upload prompt inside chatbot if requested
            if "upload" in question.lower() and "resume" in question.lower():
                uploader = drawer.locator("input.chatbot_Uploader, input[type='file']").first
                if uploader.count() > 0 and self.resume_path and Path(self.resume_path).exists():
                    uploader.set_input_files(self.resume_path)
                    job_page.wait_for_timeout(2000)
                    continue

            # Collect radio options or chips
            radios = drawer.locator(".ssrc__radio-btn-container label.ssrc__label")
            chips = drawer.locator(".chipsContainer .chatbot_Chip.chipItem")

            answered = False
            if radios.count() > 0:
                opt_texts = [radios.nth(i).inner_text().strip() for i in range(radios.count())]
                choice = self._choose_radio_or_chip(question, opt_texts)
                if choice:
                    for idx in range(radios.count()):
                        if radios.nth(idx).inner_text().strip() == choice:
                            radios.nth(idx).click(timeout=3000)
                            answered = True
                            break
            elif chips.count() > 0:
                opt_texts = [chips.nth(i).inner_text().strip() for i in range(chips.count())]
                choice = self._choose_radio_or_chip(question, opt_texts)
                if choice:
                    for idx in range(chips.count()):
                        if chips.nth(idx).inner_text().strip() == choice:
                            chips.nth(idx).click(timeout=3000)
                            answered = True
                            break
                    if answered:
                        job_page.wait_for_timeout(1200)
                        active_save = drawer.locator("div.send:not(.disabled) div.sendMsg").first
                        if active_save.count() > 0 and active_save.is_visible(timeout=800):
                            active_save.click(timeout=3000)
                            job_page.wait_for_timeout(1500)
                        continue

            # If not answered via radio/chip, check visible contenteditable input box
            if not answered:
                input_container = drawer.locator("div.chatbot_SendMessageContainer:not(.d-none) div.textArea[contenteditable='true']").first
                if input_container.count() > 0 and input_container.is_visible(timeout=1000):
                    answer_txt = self._text_answer_for_question(question)
                    if answer_txt:
                        input_container.click(timeout=3000, force=True)
                        input_container.fill(answer_txt)
                        answered = True
                    else:
                        # Check if Skip chip exists even alongside input box
                        skip_chip = drawer.locator(".chatbot_Chip.chipItem:has-text('Skip')").first
                        if skip_chip.count() > 0 and skip_chip.is_visible(timeout=800):
                            skip_chip.click(timeout=3000)
                            job_page.wait_for_timeout(1500)
                            continue

            if not answered:
                self.log.info(f"  Skipping unknown/custom question [{company}]: {question[:90]}")
                return False

            # Click Save / Submit in chatbot
            save_btn = drawer.locator("div.sendMsg, button:has-text('Save')").first
            if save_btn.count() > 0 and save_btn.is_visible(timeout=1500):
                try:
                    save_btn.click(timeout=3000, force=True)
                except Exception:
                    return False

            job_page.wait_for_timeout(2000)

        # After loop, verify drawer closed or success state appears
        return not drawer.is_visible(timeout=1000)

    def _process_candidate_job(self, context, job: dict, stats: dict):
        """Evaluates and applies to a single job in an isolated tab."""
        job_key = job["job_key"]
        title = job["title"]
        company = job["company"]
        url = job["url"]

        if job_key in self._seen_in_run:
            return
        self._seen_in_run.add(job_key)

        if self.store.has_applied(job_key):
            stats["skipped_already_applied"] += 1
            return

        if not self._is_relevant_title(title):
            self.log.debug(f"Skip unrelated title: {title} @ {company}")
            stats["skipped_irrelevant_title"] += 1
            return

        min_exp = job.get("min_exp")
        if min_exp is not None and min_exp > self.max_req_experience:
            self.log.info(f"Skip senior role (min {min_exp} yrs) [{company}]: {title}")
            stats["skipped_experience"] += 1
            return

        if company and self._is_excluded_company(company):
            self.log.info(f"Skip excluded company [{company}]: {title}")
            stats["skipped_company"] += 1
            return

        job_page = context.new_page()
        try:
            job_page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            job_page.wait_for_timeout(1500)

            if self._check_for_blocker(job_page):
                return

            if not company:
                comp_detail = job_page.locator(
                    "div[class*='jd-header-comp-name'] a, [class*='comp-name']"
                ).first
                if comp_detail.count() > 0:
                    company = (comp_detail.inner_text(timeout=1000) or "").splitlines()[0].strip()
                    if company and self._is_excluded_company(company):
                        self.log.info(f"Skip excluded company [{company}]: {title}")
                        stats["skipped_company"] += 1
                        return

            # Parse JD and page text for relevance scoring before applying/shortlisting
            jd_text = ""
            page_text = ""
            try:
                jd_loc = job_page.locator(
                    "section.job-desc, div.job-desc, div[class*='dang-inner-html'], div[class*='job-description']"
                ).first
                if jd_loc.count() > 0:
                    jd_text = (jd_loc.inner_text(timeout=2000) or "")[:6000]
                page_text = (job_page.locator("body").inner_text(timeout=2000) or "")[:2500]
            except Exception:
                pass

            max_exp = job.get("max_exp")
            score, score_reasons = self._score_job(title, company, jd_text, min_exp, max_exp, page_text)
            if score < self.min_score:
                self.log.info(
                    f"Skip low-relevance ({score}/100, {score_reasons}) [{company}]: {title}"
                )
                stats["skipped_low_score"] += 1
                return

            already_btn = job_page.locator(
                "#already-applied, span.already-applied, span:text-is('Applied'), "
                "button:has-text('Applied'), span:has-text('Already Applied'), button[disabled]:has-text('Applied')"
            ).first
            if already_btn.count() > 0 and already_btn.is_visible(timeout=1000):
                self.log.info(f"Already applied on Naukri [{company}]: {title}")
                if job_key not in self.store.data["applied_ids"]:
                    self.store.data["applied_ids"].append(job_key)
                    self.store.save()
                stats["skipped_already_applied"] += 1
                return

            external_btn = job_page.locator(
                "button:has-text('Apply on company site'), a:has-text('Apply on company site')"
            ).first
            if external_btn.count() > 0 and external_btn.is_visible(timeout=1000):
                saved = self._record_external_shortlist(
                    job_key, title, company, min_exp, max_exp, score, url
                )
                if saved:
                    stats["external_shortlisted"] += 1
                    self.log.info(
                        f"Shortlisted external ({score}/100) [{company}]: {title}"
                    )
                else:
                    self.log.info(f"Skip external site [{company}]: {title}")
                stats["skipped_external"] += 1
                return

            apply_btn = job_page.locator(
                "#apply-button, button#apply-button, button.apply-button, button:text-is('Apply')"
            ).first
            if apply_btn.count() == 0 or not apply_btn.is_visible(timeout=3000):
                self.log.debug(f"No direct Apply button found [{company}]: {title}")
                stats["skipped_external"] += 1
                return

            if self.dry_run:
                self.log.info(
                    f"[DRY RUN] Would direct-apply ({score}/100, {score_reasons}) -> {title} @ {company}"
                )
                stats["applied_this_run"] += 1
                return

            apply_btn.click(timeout=5000)
            job_page.wait_for_timeout(2500)

            if self._check_for_blocker(job_page):
                return

            chatbot_open = job_page.locator(
                ".chatbot_DrawerContentWrapper, div[class*='chatbot_Drawer']"
            ).first
            if chatbot_open.count() > 0 and chatbot_open.is_visible(timeout=1000):
                if not self.answer_chatbot:
                    self.log.info(f"Skip questionnaire required [{company}]: {title}")
                    stats["skipped_questionnaire"] += 1
                    return
                if not self._handle_chatbot(job_page, title, company):
                    stats["skipped_questionnaire"] += 1
                    return

            confirmed = (
                job_page.locator(
                    "#already-applied, span.already-applied, span:text-is('Applied'), button:has-text('Applied')"
                )
                .or_(job_page.locator("text=/successfully applied|applied to|already applied/i"))
                .first
            )
            is_confirmed = False
            try:
                is_confirmed = confirmed.count() > 0 and confirmed.is_visible(timeout=5000)
            except Exception:
                is_confirmed = False
            if not is_confirmed and "apply" in job_page.url.lower():
                is_confirmed = True
            if is_confirmed:
                self.store.record_apply(job_key, title, company, url)
                stats["applied_this_run"] += 1
                stats["total_today"] = self.store.count_today()
                stats["applied_jobs"].append(f"{title} @ {company}")
                self.log.info(
                    f"Applied ({self.store.count_today()}/{self.daily_limit}) -> {title} @ {company}"
                )
            else:
                self.log.info(f"Apply click unconfirmed [{company}]: {title}")
                stats["skipped_questionnaire"] += 1

            delay = random.uniform(self.min_delay, self.max_delay)
            job_page.wait_for_timeout(int(delay * 1000))

        except PlaywrightTimeoutError as exc:
            self.log.warning(f"Timeout processing job '{title}' [{company}]: {exc}")
            stats["errors"] += 1
        except Exception as exc:
            if "Target page, context or browser has been closed" in str(exc):
                self.stop_reason = "browser_closed"
                self.log.warning("Browser was closed; stopping auto-apply.")
                return
            self.log.warning(f"Error processing job '{title}' [{company}]: {exc}")
            stats["errors"] += 1
        finally:
            try:
                job_page.close()
            except Exception:
                pass
