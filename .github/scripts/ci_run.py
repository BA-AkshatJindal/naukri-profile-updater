"""Cross-platform helper steps for the GitHub Actions workflow."""

import hashlib
import json
import os
import pathlib
import subprocess
import sys


def get_venv_python() -> pathlib.Path:
    is_win = os.name == "nt"
    return pathlib.Path(".venv") / ("Scripts/python.exe" if is_win else "bin/python")


def step_setup():
    req_path = pathlib.Path("requirements.txt")
    req_hash = hashlib.sha256(req_path.read_bytes()).hexdigest()
    venv_dir = pathlib.Path(".venv")
    venv_py = get_venv_python()
    stamp_file = venv_dir / ".deps_sha256"

    if not venv_py.exists():
        subprocess.check_call([sys.executable, "-m", "venv", str(venv_dir)])

    installed_hash = stamp_file.read_text(encoding="utf-8").strip() if stamp_file.exists() else ""
    if installed_hash != req_hash:
        subprocess.check_call([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
        subprocess.check_call([str(venv_py), "-m", "pip", "install", "-r", str(req_path)])
        subprocess.check_call([str(venv_py), "-m", "playwright", "install", "chromium"])
        if os.name != "nt":
            subprocess.call([str(venv_py), "-m", "playwright", "install-deps", "chromium"])
        stamp_file.write_text(req_hash, encoding="utf-8")
    else:
        print("Dependencies already match requirements.txt; skipping reinstall.")


def step_env():
    def q(val: str) -> str:
        return json.dumps(val or "")

    email = os.environ.get("NAUKRI_EMAIL", "")
    pwd = os.environ.get("NAUKRI_PASSWORD", "")

    lines = [
        f"NAUKRI_EMAIL={q(email)}",
        f"NAUKRI_PASSWORD={q(pwd)}",
        'RESUME_PATH="./Akshat_Jindal_Business_and_Product_Analyst_Resume.pdf"',
        'HEADLINE_VARIANT_A="Business Analyst & AI Solutions Lead | 3 Yrs | LLMs, Agentic AI, Python, SQL, PRDs | Serving Notice"',
        'HEADLINE_VARIANT_B="Business Analyst & AI Solutions Lead | 3 Yrs | LLMs, Agentic AI, Python, SQL, PRDs | Serving Notice."',
        'PROFILE_SUMMARY="Hybrid Technical Product Analyst and Forward Deployed AI Engineer with 3 years of experience taking software products from initial discovery to live production deployment. Hands-on in both product scoping (PRDs, user stories in Jira, BPMN workflows) and technical execution—architecting backend Python services, React interfaces, relational SQL schemas, and deploying LLM/agentic workflows to Azure. Leveraged multi-agent systems and RAG pipelines across US Healthcare RCM and enterprise SaaS, cutting manual triage overhead by ~30%. Currently serving notice period and ready for immediate onboarding."',
        'KEY_SKILLS="SQL, Python, Generative AI, LLM, Large Language Models, Agentic AI, AI Agents, Claude Code, RAG, Prompt Engineering, JIRA, PRD, User Stories, REST APIs, React.js, Microsoft Azure, BPMN, UAT, Product Analytics, Product Management, Business Analysis"',
        "HEADLESS=false",
        "ACTION_DELAY_MS=1500",
        "MAX_RETRIES=2",
        "RETRY_DELAY_SEC=15",
        "RANDOM_JITTER_MAX_SEC=0",
        "SEND_NOTIFICATIONS=false",
        "AUTO_APPLY_ENABLED=true",
        "AUTO_APPLY_DAILY_LIMIT=25",
        "AUTO_APPLY_USE_RECOMMENDED=true",
        "AUTO_APPLY_EXPERIENCE=3",
        "AUTO_APPLY_MAX_REQ_EXP=3",
        "AUTO_APPLY_JOB_AGE=3",
        "AUTO_APPLY_MIN_SCORE=55",
        "AUTO_APPLY_EXTERNAL_SHORTLIST=true",
        "AUTO_APPLY_SEARCH_PAGES=5",
        'AUTO_APPLY_KEYWORDS="Product Analyst,Associate Product Manager,Product Owner,Technical Business Analyst,Business Analyst,Forward Deployed Engineer,Generative AI Engineer"',
        'AUTO_APPLY_LOCATIONS="Gurgaon,Noida,Delhi NCR,Bengaluru,Pune,Mumbai,Hyderabad"',
        'AUTO_APPLY_TITLE_INCLUDE="product analyst,associate product,product manager,product owner,product operations,product management,product engineer,apm,business analyst,business analytics,technical analyst,functional analyst,forward deployed,solutions engineer,solutions specialist,ai solutions,ai engineer,ai/ml,ai ml,artificial intelligence,generative ai,agentic ai,llm,genai"',
        'AUTO_APPLY_TITLE_EXCLUDE="principal,director,vice president,head of,senior,sr.,sr ,lead,staff,group product,avp,vp,architect,sap ,guidewire,avaloq,murex,workday,peoplesoft,siebel,fieldglass,salesforce,power bi developer,tableau developer,insurance,flow cytometry,home loan,s&op,school education,intern,fresher"',
        'AUTO_APPLY_EXCLUDE_COMPANIES="tcs,tata consultancy,tata technologies,infosys,wipro,hcl,tech mahindra,cognizant,capgemini,accenture,deloitte,ernst & young,pwc,kpmg,genpact,mphasis,ltimindtree,l&t infotech,ltm,mindtree,persistent systems,hexaware,birlasoft,zensar,cyient,sonata software,coforge,dxc technology,atos,ntt data,ust global,staffing,consultancy,consulting,consultant,recruitment,manpower,placements,talent acquisition,hr services,allied services,hiring for client,crescendo,hrm,rarr technologies,bounteous,publicis sapient,nagarro,epam,virtusa,globallogic,infotech,randstad,adecco,teamlease,quess"',
        "AUTO_APPLY_MIN_DELAY_SEC=4",
        "AUTO_APPLY_MAX_DELAY_SEC=9",
        "AUTO_APPLY_ANSWER_CHATBOT=true",
        "USER_EXPERIENCE_YEARS=3",
        "USER_CURRENT_CTC_LPA=9",
        "USER_EXPECTED_CTC_LPA=9",
        "USER_NOTICE_PERIOD_DAYS=15",
    ]
    pathlib.Path(".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def step_run():
    venv_py = get_venv_python()
    cmd = [str(venv_py), "update_profile.py", "--visible", "--retries", "2", "--once-daily"]
    if os.environ.get("DRY_RUN_INPUT", "").lower() == "true":
        cmd.append("--dry-run")
    if os.environ.get("FORCE_INPUT", "").lower() == "true":
        cmd.append("--force")
    raise SystemExit(subprocess.call(cmd))


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "setup":
        step_setup()
    elif action == "env":
        step_env()
    elif action == "run":
        step_run()
    else:
        raise SystemExit(f"Unknown action: {action!r}")
