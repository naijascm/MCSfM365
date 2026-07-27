import csv
import io
import hashlib
import re
import shutil
import subprocess
import tempfile
import time
import textwrap
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from threading import Lock
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

app = FastAPI()

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

EDGE_CANDIDATES = [
    shutil.which("msedge"),
    shutil.which("microsoft-edge"),
    shutil.which("google-chrome"),
    shutil.which("chrome"),
    shutil.which("chromium"),
    shutil.which("chromium-browser"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
EDGE_PATH = next((path for path in EDGE_CANDIDATES if path and Path(path).exists()), None)
PIR_PDF_CACHE_TTL_SECONDS = 300
PIR_PDF_CACHE_LOCK = Lock()
PIR_PDF_CACHE: dict[str, tuple[float, bytes]] = {}


# ---- Escalation data (single source of truth for the whole portal flow) ----
# Every escalation screen (dashboard list, timeline, case detail, create and
# cancel) reads from this synthetic IcM dataset so the pages stay consistent.
ESCALATIONS_CSV = (
    Path(__file__).resolve().parents[1]
    / "M365_Exchange_Synthetic_IcM_Escalations_1000_Updated(Escalations).csv"
)

# Fixed "current time" used to derive a realistic open/resolved mix from the
# dataset's lifecycle timestamps (the raw data is entirely resolved incidents).
NOW = datetime(2026, 6, 28)


# Map an IcM severity (Sev 0-4) to the portal's priority levels.
def severity_to_priority(severity):
    return {
        "Sev 0": "critical", "Sev 1": "critical", "Sev 2": "high",
        "Sev 3": "medium", "Sev 4": "low",
    }.get((severity or "").strip(), "medium")


# Map a portal priority back to a severity label (for user-created escalations).
def priority_to_severity(priority):
    return {
        "critical": "Sev 1", "high": "Sev 2", "medium": "Sev 3", "low": "Sev 4",
    }.get((priority or "").strip(), "Sev 3")


# Parse a dataset timestamp; returns None when the cell is blank/unreadable.
def parse_dt(value):
    value = (value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


# Work out where an escalation sits in its lifecycle relative to NOW.
def derive_status(row):
    created = parse_dt(row.get("Created Date"))
    if not created or created > NOW:
        return None  # not opened yet as of NOW
    for col, label, key, badge in (
        ("Resolved Date", "Resolved", "resolved", "success"),
        ("Mitigated Date", "Mitigated", "mitigated", "open"),
        ("Owned", "In Progress", "in_progress", "open"),
        ("Acknowledged", "Acknowledged", "open", "warning"),
    ):
        stamp = parse_dt(row.get(col))
        if stamp and stamp <= NOW:
            return {"label": label, "status": key, "badge": badge, "since": stamp}
    return {"label": "Open", "status": "open", "badge": "warning", "since": created}


# Turn one CSV row into the escalation dict the templates expect.
def build_escalation_record(row):
    status = derive_status(row)
    if status is None:
        return None
    created = parse_dt(row.get("Created Date"))
    return {
        "id": (row.get("ID") or "").strip(),
        "subject": (row.get("Title") or "").strip(),
        "description": (row.get("Description") or "").strip(),
        "status": status["status"],
        "status_label": status["label"],
        "status_badge": status["badge"],
        "priority": severity_to_priority(row.get("Severity")),
        "severity": (row.get("Severity") or "").strip(),
        "opened": created.strftime("%Y-%m-%d") if created else "",
        "service": (row.get("Service") or "").strip(),
        "area": (row.get("Area") or "").strip(),
        "environment": (row.get("Environment") or "").strip(),
        "cloud": (row.get("Cloud Instance") or "").strip(),
        "owner": (row.get("Owning Team") or "").strip(),
        "impact": (row.get("Customer Impact") or "").strip(),
        "resolved": status["status"] == "resolved",
        "_row": row,
        "_created": created,
        "_since": status["since"],
    }


# Load every escalation from the CSV once at startup.
def load_escalations():
    records = []
    with open(ESCALATIONS_CSV, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            record = build_escalation_record(row)
            if record and record["id"]:
                records.append(record)
    return records


# Keep the flow small and demo-friendly: a curated mix of active + resolved.
SAMPLE_SIZE = 10


# Pick a balanced sample (half active, half resolved) from the full dataset.
def select_sample(records):
    active = [r for r in records if not r["resolved"]]
    resolved = [r for r in records if r["resolved"]]
    half = SAMPLE_SIZE // 2
    return active[:half] + resolved[:SAMPLE_SIZE - half]


# Give each escalation a simple, user-facing ID (ESC-1001, ESC-1002, ...),
# keeping the original dataset id available as source_id.
def assign_display_ids(records, start=1001):
    for offset, record in enumerate(records):
        record["source_id"] = record["id"]
        record["id"] = f"ESC-{start + offset}"
    return records


ALL_ESCALATIONS = assign_display_ids(select_sample(load_escalations()))
ESCALATIONS_BY_ID = {e["id"]: e for e in ALL_ESCALATIONS}

# Escalations the current user created this session (kept in memory only).
USER_ESCALATIONS = []
# Escalation IDs the user has cancelled this session; filtered out of active views.
CANCELLED_ESCALATION_IDS = set()

# Highest existing ESC id number, used to number user-created escalations.
_MAX_ESC_ID = max(
    (int(e["id"].split("-", 1)[-1]) for e in ALL_ESCALATIONS
     if e["id"].startswith("ESC-") and e["id"].split("-", 1)[-1].isdigit()),
    default=1000,
)


# Active escalations (not yet resolved), newest first; user-created lead the list.
def get_active_escalations():
    active = [e for e in ALL_ESCALATIONS if not e["resolved"]]
    active.sort(key=lambda e: e.get("_since") or datetime.min, reverse=True)
    combined = USER_ESCALATIONS + active
    return [e for e in combined if e["id"] not in CANCELLED_ESCALATION_IDS]


# Look up a single escalation (active, resolved, or user-created) by its id.
def get_escalation_by_id(escalation_id):
    for e in USER_ESCALATIONS:
        if e["id"] == escalation_id:
            return e
    return ESCALATIONS_BY_ID.get(escalation_id)


# Headline counts shown on the escalation timeline stats row.
def active_stats():
    active = get_active_escalations()
    ages = [(NOW - e["_created"]).days for e in active if e.get("_created")]
    avg_age = round(sum(ages) / len(ages)) if ages else 0
    return {
        "total_open": len(active),
        "in_progress": sum(1 for e in active if e["status"] == "in_progress"),
        "high_priority": sum(1 for e in active if e["priority"] in ("high", "critical")),
        "avg_age": f"{avg_age}d",
    }


# Stats shown on the cancel-an-escalation screen.
def cancel_stats():
    return {
        "cancellable": len(get_active_escalations()),
        "cancelled_month": len(CANCELLED_ESCALATION_IDS),
        "avg_time": "2d",
    }


# ---- Support Dashboard (landing) data ----
NEWS = [
    {"date": "Jul 21", "title": "Users can report issues with the website using the new \"Report an Issue with the website\" button.", "tag": "Feature", "tag_kind": "feature"},
    {"date": "Jul 9", "title": "Escalation activity now refreshes automatically to show the latest support events.", "tag": "Update", "tag_kind": "update"},
    {"date": "Jul 3", "title": "Post-Incident Report page updated with clearer impact, root cause, and action sections.", "tag": "Update", "tag_kind": "update"},
    {"date": "Jun 28", "title": "Planned maintenance window: The Support Portal will be unavailable from 02:00 to 03:00 UTC.", "tag": "Maintenance", "tag_kind": "maintenance"},
]

FAQS = [
    {
        "q": "How do I submit a support escalation for a M365 product?",
        "a": "Use the <strong>Create an Escalation</strong> form to submit an escalation request. Provide a description of the issue and any relevant details to help our team investigate and respond more efficiently.",
    },
    {
        "q": "How can I track my support escalation?",
        "a": "Visit the <strong>Escalation Timeline</strong> page to view your submitted escalations, monitor their status, and open full details for each escalation.",
    },
    {
        "q": "What is a Health Report?",
        "a": "A Health Report provides insights into the overall health and status of your Microsoft 365 environment, helping you stay informed about service performance and trends.",
    },
    {
        "q": "What is a Post-Incident Report (PIR)?",
        "a": "A PIR summarizes a significant service incident, including its impact, root cause, resolution, and the actions taken to help prevent similar issues in the future.",
    },
    {
        "q": "What do the priority levels mean?",
        "a": "Priority reflects business impact. <strong>Critical</strong> and <strong>High</strong> are for widespread or urgent outages that need immediate attention, while <strong>Medium</strong> and <strong>Low</strong> are for limited-impact or non-urgent issues.",
    },
    {
        "q": "How do I cancel an escalation I no longer need?",
        "a": "Open the <strong>Escalation Timeline</strong>, select <strong>Cancel</strong> next to the escalation you want to withdraw, and confirm. Cancelled escalations are removed from your active list.",
    },
    {
        "q": "What does \u201cNudge Engineering\u201d do?",
        "a": "On an escalation's detail page, <strong>Nudge Engineering</strong> flags the escalation to the engineering team for immediate, priority attention. Use it for critical, time-sensitive issues.",
    },
    {
        "q": "How quickly will I get a response to my escalation?",
        "a": "Response times depend on the priority you select. Critical escalations are reviewed first, and you can follow live status updates on the escalation's timeline at any time.",
    },
    {
        "q": "How do I report a problem with this website itself?",
        "a": "Use the <strong>Report a System Issue</strong> button on the dashboard to tell us about problems with the portal &mdash; this is separate from submitting a product escalation.",
    },
    {
        "q": "Who can see the escalations I submit?",
        "a": "Your escalations are visible to the Microsoft support and engineering teams working your case. They are not shared with other customers.",
    },
]


# ---- Case Details data ----
# Case detail is built per-escalation from the CSV record (see build_portal_case,
# build_record_timeline, and build_quick_info further below).


# ---- Post-Incident Report data ----
# PIR_REPORTS is generated below from the resolved escalations so the PIR
# pages show the same incidents as the rest of the portal.


# Format the gap between two timestamps as a short human string.
def human_duration(start, end):
    if not start or not end or end < start:
        return "\u2014"
    minutes = int((end - start).total_seconds() // 60)
    days, rem = divmod(minutes, 1440)
    hours, mins = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if mins and not days:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " ".join(parts) or "under 1 minute"


# Build a Post-Incident Report from one resolved escalation record. The
# escalation keeps its ESC id, while the underlying IcM id becomes the incident.
def build_pir_report(record):
    row = record.get("_row", {})
    created = parse_dt(row.get("Created Date"))
    ack = parse_dt(row.get("Acknowledged"))
    mitigated = parse_dt(row.get("Mitigated Date"))
    resolved = parse_dt(row.get("Resolved Date"))
    root_cause = (row.get("Root Cause") or "").strip() or "Root cause documented in the incident record."
    tsg = (row.get("TSG") or "").strip()
    comments = [c.strip() for c in (row.get("Comments") or "").split("|") if c.strip()]
    service = record.get("service") or "Microsoft 365"
    area = record.get("area") or ""
    impact = record.get("impact") or "Customers"
    timeline_bits = []
    if ack:
        timeline_bits.append(f"acknowledged {ack:%b %d %H:%M}")
    if mitigated:
        timeline_bits.append(f"mitigated {mitigated:%b %d %H:%M}")
    if resolved:
        timeline_bits.append(f"resolved {resolved:%b %d %H:%M}")
    timeline_summary = ("Incident " + ", ".join(timeline_bits) + ".") if timeline_bits else "Incident lifecycle recorded."
    return {
        "escalation": record["id"],
        "customer": "Microsoft 365 Customer",
        "contact": "support@microsoft.com",
        "opened": f"{created:%Y-%m-%d %H:%M} UTC" if created else "\u2014",
        "incident": {
            "service": service,
            "id": record.get("source_id") or record["id"],
            "date": f"{created:%Y-%m-%d %H:%M} UTC" if created else "\u2014",
        },
        "severity": record["severity"],
        "status": record["status_label"],
        "region": record.get("cloud") or record.get("environment") or "Global",
        "impacted": impact,
        "duration": human_duration(created, resolved),
        "summary": record.get("subject") or "Incident summary unavailable.",
        "details": {
            "affected_services": ", ".join(p for p in [service, area] if p),
            "timeline_summary": timeline_summary,
            "customer_experience": record.get("description") or "Customers experienced a service disruption.",
            "business_impact": f"Impact scope: {impact}.",
            "time_to_detect": human_duration(created, ack),
            "time_to_resolve": human_duration(created, resolved),
            "detection_method": comments[0] if comments else "Automated monitoring signal.",
            "reported_by": record.get("owner") or "On-call engineering.",
            "fix_steps": f"Followed troubleshooting guide: {tsg}." if tsg else "Applied standard mitigation and verified recovery.",
            "customer_comms": "Updates were shared through Service Health and the account team.",
            "simple_explanation": root_cause,
            "cause": root_cause,
            "fix": f"Mitigation applied per {tsg}." if tsg else "Mitigation applied and service verified.",
            "worse_factors": [
                f"Root cause: {root_cause}",
                f"Impact scope: {impact}.",
            ],
            "trace_steps": comments or ["Incident detected.", "Mitigation applied.", "Service restored."],
        },
    }


# Post-Incident Reports for every resolved escalation in the dataset.
PIR_REPORTS = [build_pir_report(r) for r in ALL_ESCALATIONS if r["resolved"]]

PIR_INCIDENT = PIR_REPORTS[0]["incident"]

PIR_IMMEDIATE_ACTIONS = [
    {"title": "Audit your current deployment configs", "desc": "Review all gateway and auth service settings for zero or null values in request-limit fields before your next deployment."},
    {"title": "Add a pre-deployment validation step", "desc": "Ensure your pipeline rejects configs where critical numeric values are zero or blank. This is the single most effective safeguard against this class of error."},
    {"title": "Require a second reviewer for sensitive changes", "desc": "Any change to gateway settings, auth services, or request limits should require a second engineer's approval before it can be merged or deployed."},
    {"title": "Update your Service Health notification settings", "desc": "Make sure your team is subscribed to Microsoft Service Health alerts so you're notified immediately if a similar incident occurs in the future."},
]

PIR_PREVENTION = [
    {"title": "Mirror your test environment to production traffic", "desc": "A test environment that doesn't reflect real traffic volumes will miss errors that only appear at scale. Sync your test config with live traffic patterns regularly."},
    {"title": "Implement gradual rollouts (canary deployments)", "desc": "Roll changes out to 1% of traffic first. If error rates spike, the rollout stops automatically before it reaches all users."},
    {"title": "Set up automated rollback triggers", "desc": "Configure your monitoring system to automatically revert a deployment if error rates exceed a set threshold within minutes of going live."},
    {"title": "Run a tabletop exercise for this scenario", "desc": "Have your on-call team simulate a zero-value config incident so detection and rollback steps are practiced before a real incident occurs."},
]


# ---- Tenant Health Report data ----
TENANTS = {
    "jane.cooper@contoso.com": {
        "name": "Northbridge Financial Group",
        "id": "TNT-004821",
        "plan": "Enterprise",
        "score": 87,
        "active_cases": 14,
        "critical": 2,
    },
    "mark.davis@contoso.com": {
        "name": "Acme Corporation",
        "id": "TNT-003456",
        "plan": "Premium",
        "score": 92,
        "active_cases": 8,
        "critical": 1,
    },
    "sarah.chen@contoso.com": {
        "name": "TechVision Inc",
        "id": "TNT-005678",
        "plan": "Standard",
        "score": 78,
        "active_cases": 22,
        "critical": 3,
    },
}

# Default tenant for unknown users
DEFAULT_TENANT = {
    "name": "Northbridge Financial Group",
    "id": "TNT-004821",
    "plan": "Enterprise",
    "score": 87,  # Will be recalculated dynamically
    "active_cases": 7,
    "critical": 2,
}

def calculate_health_score():
    """Calculate health score dynamically based on cases, services, and SLA compliance."""
    score = 100.0
    
    # Deduct points for critical cases (-5 per critical)
    critical_count = sum(1 for case in HEALTH_CASES if case["priority"] == "critical")
    score -= critical_count * 5
    
    # Deduct points for high priority cases (-3 per high)
    high_count = sum(1 for case in HEALTH_CASES if case["priority"] == "high")
    score -= high_count * 3
    
    # Deduct points for degraded or interrupted services
    for service in AVAILABILITY:
        if service["state"] == "warn":
            score -= 2
        elif service["state"] == "bad":
            score -= 5
    
    # Adjust based on SLA compliance (if below 98%, deduct additional points)
    sla_metric = next((m for m in HEALTH_METRICS if "SLA" in m["label"]), None)
    if sla_metric:
        sla_value = float(sla_metric["value"].rstrip("%"))
        if sla_value < 98:
            score -= (98 - sla_value) * 1.5
    
    # Ensure score is between 0 and 100
    return max(0, min(100, round(score)))


def get_tenant_for_user(email: str):
    """Create a tenant based on the logged-in user's email."""
    if not email:
        return DEFAULT_TENANT
    
    email = email.strip().lower()
    # Extract the name from email (e.g., "jane.cooper@contoso.com" -> "Jane Cooper")
    name_part = email.split("@")[0]  # Get "jane.cooper"
    full_name = " ".join(word.capitalize() for word in name_part.split("."))  # "Jane Cooper"
    
    return {
        "name": full_name,
        "id": f"TNT-{hash(email) % 1000000:06d}",
        "plan": "Enterprise",
        "score": calculate_health_score(),
        "active_cases": len(HEALTH_CASES),
        "critical": sum(1 for case in HEALTH_CASES if case["priority"] == "critical"),
    }

AVAILABILITY = [
    {"name": "Core Banking API", "pct": "99.8%", "state": "ok"},
    {"name": "Payment Processing", "pct": "97.2%", "state": "warn"},
    {"name": "Authentication Service", "pct": "100%", "state": "ok"},
    {"name": "Reporting Engine", "pct": "99.1%", "state": "ok"},
    {"name": "Data Sync Service", "pct": "94.3%", "state": "bad"},
    {"name": "Notification Gateway", "pct": "98.7%", "state": "ok"},
]

HEALTH_CASES = [
    {"id": "CAS-18842", "title": "Data Sync Service outage â€” batch reconciliation blocked", "priority": "critical", "prio_kind": "high", "status": "Engineering Investigation", "status_kind": "open", "team": "Platform Reliability", "updated": "2h ago"},
    {"id": "CAS-18819", "title": "Payment authorization intermittent 503 errors", "priority": "critical", "prio_kind": "high", "status": "Mitigation", "status_kind": "danger", "team": "Payments Engineering", "updated": "5h ago"},
    {"id": "CAS-18801", "title": "Reporting Engine slow query on large date-range exports", "priority": "high", "prio_kind": "medium", "status": "Routed to Designated Team", "status_kind": "danger", "team": "Data Platform", "updated": "1d ago"},
    {"id": "CAS-18790", "title": "Notification Gateway delivery delays exceeding 30 seconds", "priority": "high", "prio_kind": "medium", "status": "Triaged", "status_kind": "warning", "team": "Messaging Services", "updated": "2d ago"},
    {"id": "CAS-18776", "title": "Auth token refresh race condition under concurrent load", "priority": "medium", "prio_kind": "low", "status": "Engineering Investigation", "status_kind": "open", "team": "Identity & Access", "updated": "3d ago"},
    {"id": "CAS-18720", "title": "Monthly statement PDF generation intermittent failure", "priority": "medium", "prio_kind": "low", "status": "Open", "status_kind": "open", "team": "Document Services", "updated": "5d ago"},
    {"id": "CAS-18698", "title": "Audit log ingestion lag exceeding 15 minutes", "priority": "low", "prio_kind": "low", "status": "Open", "status_kind": "open", "team": "Observability", "updated": "6d ago"},
]

JOURNEY = [
    {"kind": "done", "name": "Issue Identified", "time": "Jul 11 Â· 14:22"},
    {"kind": "done", "name": "Triaged", "time": "Jul 11 Â· 14:48"},
    {"kind": "done", "name": "Routed to Designated Team", "time": "Jul 11 Â· 15:05"},
    {"kind": "current", "name": "Engineering Investigation", "time": "Jul 11 Â· 17:30"},
    {"kind": "pending", "name": "Mitigation", "time": "Pending"},
    {"kind": "pending", "name": "Escalation Resolved & Summary", "time": "Pending"},
]

HEALTH_METRICS = [
    {"label": "Avg Response Time", "value": "2.4h", "delta": "-12%", "dir": "up", "hint": "vs last 30d"},
    {"label": "Avg Resolution Time", "value": "18.6h", "delta": "-8%", "dir": "up", "hint": "vs last 30d"},
    {"label": "Critical Incident Count", "value": "2", "delta": "", "dir": "up", "hint": "this period"},
    {"label": "Recurring Issue Count", "value": "3", "delta": "+1%", "dir": "down", "hint": "vs last 30d"},
    {"label": "Active Monitoring Alerts", "value": "7", "delta": "-3%", "dir": "up", "hint": "vs last week"},
    {"label": "SLA Compliance Rate", "value": "98.5%", "delta": "+2.1%", "dir": "up", "hint": "vs last 30d"},
]

HEALTH_TRENDS = [
    {"month": "Jan", "inc": 3, "inc_w": 30, "rec": 1, "rec_w": 20, "health": 92, "res": 21, "res_w": 70},
    {"month": "Feb", "inc": 4, "inc_w": 40, "rec": 1, "rec_w": 20, "health": 91, "res": 22, "res_w": 73},
    {"month": "Mar", "inc": 6, "inc_w": 60, "rec": 2, "rec_w": 40, "health": 89, "res": 20, "res_w": 67},
    {"month": "Apr", "inc": 3, "inc_w": 30, "rec": 1, "rec_w": 20, "health": 93, "res": 18, "res_w": 60},
    {"month": "May", "inc": 7, "inc_w": 70, "rec": 3, "rec_w": 60, "health": 88, "res": 21, "res_w": 70},
    {"month": "Jun", "inc": 9, "inc_w": 90, "rec": 4, "rec_w": 80, "health": 85, "res": 25, "res_w": 83},
]

BENEFITS = [
    {"icon": "\u26a1", "title": "Faster Mitigation", "desc": "Issues can be prioritized and addressed more quickly."},
    {"icon": "\U0001f501", "title": "Easier Access to Engineering Updates", "desc": "Customers gain visibility into engineering progress."},
    {"icon": "\U0001f6e1", "title": "Greater Visibility", "desc": "Full awareness of escalation status, escalation stage, and tenant health."},
    {"icon": "\U0001f4c8", "title": "Proactive Monitoring", "desc": "Earlier identification of recurring issues and potential risks."},
]

# At-a-glance KPI cards shown above the Historical Trends table.
TREND_SUMMARY = [
    {"label": "Avg Health Score", "value": "88.8", "delta": "+2", "dir": "up", "hint": "6-month average"},
    {"label": "Total Incidents", "value": "32", "delta": "-11%", "dir": "up", "hint": "vs prior 6 months"},
    {"label": "Recurring Issues", "value": "14", "delta": "+1", "dir": "down", "hint": "still trending up"},
    {"label": "Avg Resolution", "value": "20.8h", "delta": "-6%", "dir": "up", "hint": "faster than before"},
]

# Plain-language takeaways rendered under the trends table.
TREND_NOTES = [
    "Health score has stayed in the \u201cGood\u201d band (85\u201393) across all six months.",
    "Incidents peaked in June (9), the highest month in the period.",
    "Recurring issues remain the top watch item — up slightly over the period.",
    "Average resolution time improved to 18h in April, the best in the period.",
]

# Sidebar navigation for the Tenant Health Report (label, icon, route, key).
HEALTH_NAV = [
    {"key": "exec", "label": "Executive Summary", "icon": "&#9889;", "href": "/health"},
    {"key": "metrics", "label": "Key Metrics", "icon": "&#128202;", "href": "/health/metrics"},
    {"key": "trends", "label": "Historical Trends", "icon": "&#128200;", "href": "/health/trends"},
]


@app.get("/")
async def index():
    return RedirectResponse(url="/login", status_code=302)


# Check email/password against the sign-in rules; return an error message or "" if valid.
def validate_credentials(email, password):
    email = (email or "").strip()
    if "@" not in email or ".com" not in email.lower():
        return "Email must include an \u201c@\u201d symbol and \u201c.com\u201d."
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not any(c.isupper() for c in password):
        return "Password must include at least one uppercase letter."
    if not any(not c.isalnum() for c in password):
        return "Password must include at least one special symbol."
    return ""


@app.get("/login", response_class=HTMLResponse)
async def login(request: Request):
    return templates.TemplateResponse(
        request=request, name="login.html", context={"title": "MCS"},
    )


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "title": "MCS",
            "news": NEWS,
            "faqs": FAQS,
            "escalations": get_active_escalations()[:5],
            "nav_items": [],
        },
    )


# Dedicated FAQ page reached from the "FAQ" link in the shared header.
@app.get("/faq", response_class=HTMLResponse)
async def faq(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="faq.html",
        context={"title": "MCS", "faqs": FAQS},
    )


@app.post("/dashboard", response_class=HTMLResponse)
async def dashboard_post(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
):
    # Enforce the sign-in rules on the server so they can't be bypassed.
    error = validate_credentials(email, password)
    if error:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"title": "MCS", "error": error},
            status_code=400,
        )
    response = templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "title": "MCS",
            "news": NEWS,
            "faqs": FAQS,
            "escalations": get_active_escalations()[:5],
            "nav_items": [],
        },
    )
    # Remember the signed-in user so their name shows in the header everywhere.
    response.set_cookie("user_email", email.strip(), max_age=86400, path="/")
    return response


# Escalation lifecycle steps with their timestamps, in order.
_ESCALATION_STEPS = [
    ("Requested", "10:32 AM"),
    ("Routed to Engineering", "10:35 AM"),
    ("In Progress", "10:40 AM"),
    ("Completed", "11:52 AM"),
]

# Highest escalation stage; at this stage the case is resolved.
MAX_STAGE = 4


# Build the escalation step markers (done/current/pending) for a given stage.
def build_escalation(stage):
    steps = []
    for index, (label, time) in enumerate(_ESCALATION_STEPS, start=1):
        if stage >= MAX_STAGE or stage > index:
            kind = "done"
        elif stage == index:
            kind = "current"
        else:
            kind = "pending"
        steps.append({"kind": kind, "label": label, "time": time if kind != "pending" else "—"})
    return steps


# Build the case timeline from the escalation's real lifecycle timestamps,
# marking milestones that have already happened (relative to NOW) as done.
def build_record_timeline(record, stage=0, impact=None):
    milestones = [
        ("Created Date", "Escalation Created", "Escalation opened from a monitoring signal."),
        ("Acknowledged", "Acknowledged", "On-call engineer acknowledged the escalation."),
        ("Owned", "Owned", f"Ownership taken by {record.get('owner') or 'the engineering team'}."),
        ("Mitigated Date", "Mitigated", "Customer impact mitigated; monitoring for recovery."),
        ("Resolved Date", "Resolved", "Root cause addressed and escalation resolved."),
    ]
    row = record.get("_row", {})
    timeline = []
    for col, title, desc in milestones:
        stamp = parse_dt(row.get(col))
        if stamp and stamp <= NOW:
            timeline.append({
                "kind": "done", "title": title,
                "time": stamp.strftime("%b %d, %Y %I:%M %p"), "desc": desc,
            })
    # Manual Nudge-to-Engineering events, appended when the user escalates.
    if stage >= 1:
        label = (impact or "critical").capitalize()
        timeline.append({
            "kind": "done", "title": "Escalation Requested",
            "time": NOW.strftime("%b %d, %Y %I:%M %p"),
            "desc": f"Escalation submitted to Engineering ({label} impact).",
        })
    if stage >= MAX_STAGE and not record["resolved"]:
        timeline.append({
            "kind": "done", "title": "Issue Resolved",
            "time": NOW.strftime("%b %d, %Y %I:%M %p"),
            "desc": "Engineering confirmed resolution of the escalation.",
        })
    # Highlight the most recent event as the current step for open escalations.
    if timeline and not record["resolved"] and stage < MAX_STAGE:
        timeline[-1]["kind"] = "current"
    return timeline


# Quick-info panel values pulled straight from the escalation record.
def build_quick_info(record):
    return {
        "Service": record.get("service") or "—",
        "Area": record.get("area") or "—",
        "Environment": record.get("environment") or "—",
        "Cloud Instance": record.get("cloud") or "—",
    }


# Assemble the case dict for a specific escalation record. `stage` drives the
# manual Nudge-to-Engineering flow (0 = not requested, 1-3 = in progress,
# 4 = resolved); already-resolved records are shown as resolved regardless.
def build_portal_case(record, stage=0, impact=None):
    stage = max(0, min(stage, MAX_STAGE))
    resolved = record["resolved"] or stage >= MAX_STAGE
    since = record.get("_since")
    age_hrs = int((NOW - since).total_seconds() // 3600) if since else 0
    return {
        "id": record["id"],
        "title": record["subject"],
        "severity": record["severity"],
        "status": "Resolved" if resolved else record["status_label"],
        "priority": record["priority"].capitalize(),
        "owner": record.get("owner") or "Unassigned",
        "description": record.get("description") or record["subject"],
        "last_updated": f"{age_hrs} hrs ago" if age_hrs else "recently",
        "created": record.get("opened"),
        "affected": record.get("impact") or "Under assessment",
        "resolved": resolved,
        "requested": stage >= 1,
        "stage": stage,
        "max_stage": MAX_STAGE,
        "impact": impact or "",
    }


@app.get("/portal/case", response_class=HTMLResponse)
async def portal_case(request: Request, stage: int | None = None, impact: str | None = None, escalation: str | None = None):
    record = get_escalation_by_id(escalation) if escalation else None
    if record is None:
        active = get_active_escalations()
        record = active[0] if active else ALL_ESCALATIONS[0]
    # Resolved escalations open in their finished state; open ones start un-nudged.
    effective_stage = stage if stage is not None else (MAX_STAGE if record["resolved"] else 0)
    # Reaching the final stage completes the escalation: resolve it so it leaves
    # the active timeline and its Post-Incident Report becomes available.
    if effective_stage >= MAX_STAGE and not record["resolved"]:
        resolve_escalation(record["id"])
    case = build_portal_case(record, effective_stage, impact)
    return templates.TemplateResponse(
        request=request,
        name="portal_case.html",
        context={
            "title": "MCS",
            "breadcrumb": "Escalations / " + case["id"],
            "case": case,
            "timeline": build_record_timeline(record, case["stage"], impact),
            "escalation": build_escalation(case["stage"]) if case["requested"] else [],
            "quick_info": build_quick_info(record),
        },
    )


# Submit an escalation request, then redirect into the in-progress flow (stage 1).
@app.post("/portal/case/escalate")
async def portal_case_escalate(request: Request, impact: str = Form("critical"), escalation: str = Form("")):
    url = f"/portal/case?stage=1&impact={impact}"
    if escalation:
        url += f"&escalation={escalation}"
    return RedirectResponse(url=url, status_code=303)


# Mark an escalation as resolved: update its record and, if newly resolved,
# generate its Post-Incident Report so it appears on the PIR page. Resolved
# escalations drop out of get_active_escalations(), removing them from the
# dashboard and escalation timeline.
def resolve_escalation(escalation_id):
    record = get_escalation_by_id(escalation_id)
    if record is None or record.get("resolved"):
        return False
    record["resolved"] = True
    record["status"] = "resolved"
    record["status_label"] = "Resolved"
    record["status_badge"] = "success"
    record["_since"] = NOW
    # Stamp a resolved time so the PIR duration and timeline read correctly.
    row = record.setdefault("_row", {})
    row.setdefault("Created Date", (record.get("opened") or NOW.strftime("%Y-%m-%d")))
    row["Resolved Date"] = NOW.strftime("%Y-%m-%d %H:%M")
    # Add a PIR for this escalation if one isn't already listed.
    if not any(report["escalation"] == record["id"] for report in PIR_REPORTS):
        PIR_REPORTS.insert(0, build_pir_report(record))
    return True


# Handle a "Mark as Resolved" action from the case page: resolve the escalation
# and return to the case, which now shows its resolved state and PIR link.
@app.post("/portal/case/resolve")
async def portal_case_resolve(request: Request, escalation: str = Form("")):
    resolve_escalation(escalation)
    url = "/portal/case"
    if escalation:
        url += f"?escalation={escalation}"
    return RedirectResponse(url=url, status_code=303)


@app.get("/portal", response_class=HTMLResponse)
async def portal_timeline(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_timeline.html",
        context={
            "title": "MCS",
            "breadcrumb": "Escalation Timeline",
            "escalations": get_active_escalations(),
            "stats": active_stats(),
        },
    )


# Show the Create an Escalation form.
@app.get("/portal/new", response_class=HTMLResponse)
async def portal_new(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_new.html",
        context={
            "title": "MCS",
            "breadcrumb": "Create an Escalation",
        },
    )


# Handle the Create an Escalation submission and confirm with a new escalation id.
@app.post("/portal/new", response_class=HTMLResponse)
async def portal_new_submit(
    request: Request,
    subject: str = Form(""),
    category: str = Form(""),
    category_other: str = Form(""),
    priority: str = Form("medium"),
    description: str = Form(""),
    contact: str = Form(""),
):
    # When "Other" is chosen, use the free-text issue the user typed.
    if category == "Other" and category_other.strip():
        category = category_other.strip()
    # Give the new escalation an ESC id and add it to the in-memory list so it
    # appears consistently on the dashboard, timeline, and cancel screens.
    new_escalation_id = f"ESC-{_MAX_ESC_ID + len(USER_ESCALATIONS) + 1}"
    record = {
        "id": new_escalation_id,
        "subject": subject.strip() or "New escalation",
        "description": description.strip() or subject.strip() or "No description provided.",
        "status": "open",
        "status_label": "Open",
        "status_badge": "warning",
        "priority": priority,
        "severity": priority_to_severity(priority),
        "opened": NOW.strftime("%Y-%m-%d"),
        "service": category.strip() or "General",
        "area": "",
        "environment": "Production",
        "cloud": "",
        "owner": "Unassigned",
        "impact": "Under assessment",
        "resolved": False,
        "_row": {"Created Date": NOW.strftime("%Y-%m-%d %H:%M")},
        "_created": NOW,
        "_since": NOW,
    }
    USER_ESCALATIONS.insert(0, record)
    ESCALATIONS_BY_ID[new_escalation_id] = record
    return templates.TemplateResponse(
        request=request,
        name="portal_new.html",
        context={
            "title": "MCS",
            "breadcrumb": "Create an Escalation",
            "submitted": True,
            "new_escalation_id": new_escalation_id,
        },
    )


@app.get("/portal/history", response_class=HTMLResponse)
async def portal_history(request: Request):
    return RedirectResponse(url="/portal", status_code=302)


@app.get("/portal/cancel", response_class=HTMLResponse)
async def portal_cancel(request: Request, escalation: str | None = None):
    active = get_active_escalations()
    active_ids = {e["id"] for e in active}
    selected = escalation if escalation in active_ids else None
    visible = [e for e in active if e["id"] == selected] if selected else active
    return templates.TemplateResponse(
        request=request,
        name="portal_cancel.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cancel an Escalation",
            "escalations": visible,
            "stats": cancel_stats(),
            "selected_escalation": selected,
        },
    )


# Handle a cancellation: remove the escalation from active views and confirm.
@app.post("/portal/cancel", response_class=HTMLResponse)
async def portal_cancel_submit(request: Request, escalation: str = Form("")):
    if escalation:
        CANCELLED_ESCALATION_IDS.add(escalation)
    return templates.TemplateResponse(
        request=request,
        name="portal_cancel.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cancel an Escalation",
            "escalations": get_active_escalations(),
            "stats": cancel_stats(),
            "cancelled_id": escalation,
        },
    )


@app.get("/report", response_class=HTMLResponse)
async def report(request: Request):
    return templates.TemplateResponse(
        request=request, name="report.html", context={"title": "MCS"},
    )


@app.post("/report", response_class=HTMLResponse)
async def report_post(request: Request):
    return templates.TemplateResponse(
        request=request, name="report.html", context={"title": "MCS"},
    )


# ---- Informational / legal footer pages ----
# Each entry drives the shared info_page.html template.
INFO_PAGES = {
    "privacy": {
        "page_title": "Privacy & Cookies",
        "page_subtitle": "How Mission Critical Services for M365 handles your information.",
        "updated": "July 2026",
        "sections": [
            {"body": [
                "This portal is an internal Microsoft tool for managing customer escalations, service health, and post-incident reports. We are committed to protecting the privacy of the people who use it.",
            ]},
            {"heading": "Information we collect", "body": [
                "We collect only the information needed to operate the portal and support your escalations:",
            ], "bullets": [
                "Your sign-in email, used to personalize your experience and attribute the escalations you create.",
                "Escalation and incident details you submit, so our teams can investigate and respond.",
                "Basic usage information used to keep the service reliable and secure.",
            ]},
            {"heading": "Cookies", "body": [
                "We use a small number of essential cookies to keep you signed in and to remember your session. These cookies are required for the portal to function and are not used for advertising.",
            ]},
            {"heading": "How we use your information", "body": [
                "Your information is used to route and resolve escalations, generate post-incident reports, and improve the reliability of Microsoft 365 services. We do not sell your information.",
            ]},
            {"heading": "Contact", "body": [
                "For privacy questions, please reach out through the <a href=\"/contact\" class=\"link-strong\">Contact Support</a> page.",
            ]},
        ],
    },
    "terms": {
        "page_title": "Terms of Use",
        "page_subtitle": "The terms that govern your use of this portal.",
        "updated": "July 2026",
        "sections": [
            {"body": [
                "By accessing Mission Critical Services for M365, you agree to these Terms of Use. If you do not agree, please do not use the portal.",
            ]},
            {"heading": "Acceptable use", "body": [
                "This portal is provided for legitimate incident-management and service-health activities. You agree to:",
            ], "bullets": [
                "Use the portal only for authorized business purposes.",
                "Provide accurate information when creating or updating escalations.",
                "Keep your sign-in credentials confidential and not share your access.",
                "Not attempt to disrupt, reverse-engineer, or gain unauthorized access to the service.",
            ]},
            {"heading": "Content and data", "body": [
                "Information submitted through the portal remains subject to Microsoft's internal data-handling policies. Do not submit real customer personal data or secrets where they are not required.",
            ]},
            {"heading": "Availability", "body": [
                "We work to keep the portal available and accurate, but it is provided on an \"as is\" basis and may change or be unavailable during maintenance.",
            ]},
            {"heading": "Changes to these terms", "body": [
                "We may update these terms from time to time. Continued use of the portal after an update constitutes acceptance of the revised terms.",
            ]},
        ],
    },
    "accessibility": {
        "page_title": "Accessibility",
        "page_subtitle": "Our commitment to an inclusive experience for everyone.",
        "updated": "July 2026",
        "sections": [
            {"body": [
                "Microsoft is committed to making its products and services accessible to everyone. We aim for this portal to meet Web Content Accessibility Guidelines (WCAG) 2.1 Level AA.",
            ]},
            {"heading": "Accessibility features", "body": [
                "The portal is designed to support a wide range of assistive technologies:",
            ], "bullets": [
                "Full keyboard navigation across pages, tables, and interactive controls.",
                "Semantic markup and ARIA labels for screen-reader compatibility.",
                "Sufficient color contrast and clear focus indicators.",
                "Responsive layouts that adapt to zoom and different screen sizes.",
            ]},
            {"heading": "Ongoing improvement", "body": [
                "Accessibility is an ongoing effort. We regularly review the portal and welcome feedback that helps us improve.",
            ]},
            {"heading": "Report an accessibility issue", "body": [
                "If you encounter a barrier, please let us know through the <a href=\"/contact\" class=\"link-strong\">Contact Support</a> page so we can address it.",
            ]},
        ],
    },
    "contact": {
        "page_title": "Contact Support",
        "page_subtitle": "Get help with the portal or an active escalation.",
        "sections": [
            {"body": [
                "Our support team is here to help. Choose the option that best fits your need.",
            ]},
            {"heading": "Portal support", "body": [
                "For issues with the portal itself — sign-in problems, errors, or unexpected behavior — use the <a href=\"/report\" class=\"link-strong\">Report a System Issue</a> tool, or email us:",
            ], "bullets": [
                "Email: <a href=\"mailto:support@microsoft.com\" class=\"link-strong\">support@microsoft.com</a>",
                "Hours: 24 hours a day, 7 days a week.",
            ]},
            {"heading": "Escalation help", "body": [
                "To open a new product escalation, use <a href=\"/portal/new\" class=\"link-strong\">Create an Escalation</a>. To track an existing one, visit the <a href=\"/portal\" class=\"link-strong\">Escalation Timeline</a>.",
            ]},
            {"heading": "Response times", "body": [
                "Response times depend on the priority of your escalation. Critical issues are reviewed first, and you can follow live status updates on each escalation's timeline.",
            ]},
        ],
    },
}


def _render_info_page(request: Request, key: str, active_nav: str = ""):
    page = INFO_PAGES[key]
    return templates.TemplateResponse(
        request=request,
        name="info_page.html",
        context={"title": "MCS", "active_nav": active_nav, **page},
    )


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page(request: Request):
    return _render_info_page(request, "privacy")


@app.get("/terms", response_class=HTMLResponse)
async def terms_page(request: Request):
    return _render_info_page(request, "terms")


@app.get("/accessibility", response_class=HTMLResponse)
async def accessibility_page(request: Request):
    return _render_info_page(request, "accessibility")


@app.get("/contact", response_class=HTMLResponse)
async def contact_page(request: Request):
    return _render_info_page(request, "contact")


def _pir_report_for_escalation(escalation: str | None):
    if escalation:
        for report in PIR_REPORTS:
            if report["escalation"] == escalation:
                return report
        return None
    return PIR_REPORTS[0]


def _pir_context(active: str, escalation: str | None = None, **extra):
    selected = _pir_report_for_escalation(escalation)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for escalation '{escalation}'.")
    context = {
        "title": "MCS",
        "incident": selected["incident"],
        "active": active,
        "escalation": selected["escalation"],
        "report_meta": selected,
    }
    context.update(extra)
    return context

def build_pir_pdf_wysiwyg(source_url: str) -> bytes:
    if EDGE_PATH is None:
        raise RuntimeError("Microsoft Edge is not available for PDF rendering.")

    parsed_source = urllib.parse.urlsplit(source_url)
    source_root = f"{parsed_source.scheme}://{parsed_source.netloc}"

    with tempfile.TemporaryDirectory() as temp_dir:
        pdf_path = Path(temp_dir) / "pir-report.pdf"
        profile_dir = Path(temp_dir) / "edge-profile"
        html_path = Path(temp_dir) / "pir-report.html"

        html = urllib.request.urlopen(source_url, timeout=30).read().decode("utf-8")
        html = html.replace('href="/', f'href="{source_root}/')
        html = html.replace('src="/', f'src="{source_root}/')
        html = re.sub(r'(<a\b[^>]*?)\s+href="[^"]*"', r"\1", html)
        html_path.write_text(html, encoding="utf-8")

        command = [
            EDGE_PATH,
            "--headless=new",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--no-first-run",
            "--no-default-browser-check",
            "--run-all-compositor-stages-before-draw",
            "--virtual-time-budget=2500",
            "--print-to-pdf-no-header",
            f"--user-data-dir={profile_dir}",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if pdf_path.exists() and pdf_path.stat().st_size > 0:
                break
            if process.poll() is not None:
                break
            time.sleep(0.5)

        if not pdf_path.exists() or pdf_path.stat().st_size == 0:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            raise TimeoutError("Timed out waiting for Edge to write the PDF file.")

        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        return pdf_path.read_bytes()


def build_pir_pdf_fallback(incident: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 54

    def line(text: str, gap: int = 14):
        nonlocal y
        if y <= 60:
            pdf.showPage()
            y = height - 54
        pdf.drawString(54, y, text)
        y -= gap

    pdf.setTitle(f"PIR {incident['id']}")
    pdf.setFont("Helvetica-Bold", 14)
    line("Post-Incident Report", 20)

    pdf.setFont("Helvetica", 11)
    line(f"Service: {incident['service']}")
    line(f"Incident ID: {incident['id']}")
    line(f"Date: {incident['date']}", 22)

    pdf.setFont("Helvetica-Bold", 12)
    line("Immediate Actions", 18)
    pdf.setFont("Helvetica", 10)
    for item in PIR_IMMEDIATE_ACTIONS:
        line(f"- {item['title']}", 13)
        for wrapped in textwrap.wrap(item["desc"], width=90):
            line(f"  {wrapped}", 12)
        line("", 8)

    pdf.setFont("Helvetica-Bold", 12)
    line("Prevention", 18)
    pdf.setFont("Helvetica", 10)
    for item in PIR_PREVENTION:
        line(f"- {item['title']}", 13)
        for wrapped in textwrap.wrap(item["desc"], width=90):
            line(f"  {wrapped}", 12)
        line("", 8)

    pdf.save()
    return buffer.getvalue()


def _get_cached_pir_pdf(cache_key: str) -> bytes | None:
    with PIR_PDF_CACHE_LOCK:
        cached = PIR_PDF_CACHE.get(cache_key)
        if not cached:
            return None
        created_at, content = cached
        if (time.monotonic() - created_at) > PIR_PDF_CACHE_TTL_SECONDS:
            PIR_PDF_CACHE.pop(cache_key, None)
            return None
        return content


def _set_cached_pir_pdf(cache_key: str, content: bytes):
    with PIR_PDF_CACHE_LOCK:
        PIR_PDF_CACHE[cache_key] = (time.monotonic(), content)


@app.get("/pir", response_class=HTMLResponse)
async def pir_escalation_list(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_index.html",
        context={
            "title": "MCS",
            "pir_reports": PIR_REPORTS,
        },
    )


@app.get("/pir/overview", response_class=HTMLResponse)
async def pir_overview(request: Request, escalation: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_overview.html",
        context=_pir_context("overview", escalation=escalation),
    )


@app.get("/pir/impact", response_class=HTMLResponse)
async def pir_impact(request: Request, escalation: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_impact.html",
        context=_pir_context("impact", escalation=escalation),
    )


@app.get("/pir/detection", response_class=HTMLResponse)
async def pir_detection(request: Request, escalation: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_detection.html",
        context=_pir_context("detection", escalation=escalation),
    )


@app.get("/pir/actions", response_class=HTMLResponse)
async def pir_actions(request: Request, escalation: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_actions.html",
        context=_pir_context(
            "actions",
            escalation=escalation,
            immediate_actions=PIR_IMMEDIATE_ACTIONS,
            prevention=PIR_PREVENTION,
        ),
    )


@app.get("/pir/base", response_class=HTMLResponse)
async def pir_base_preview(request: Request, escalation: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_base.html",
        context=_pir_context("overview", escalation=escalation),
    )


@app.get("/pir/print", response_class=HTMLResponse)
async def pir_print(request: Request, escalation: str | None = None):
    selected = _pir_report_for_escalation(escalation)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for escalation '{escalation}'.")
    return templates.TemplateResponse(
        request=request,
        name="pir_print.html",
        context={
            "title": "MCS",
            "escalation": selected["escalation"],
            "incident": selected["incident"],
            "report_meta": selected,
            "immediate_actions": PIR_IMMEDIATE_ACTIONS,
            "prevention": PIR_PREVENTION,
            "active": "overview",
        },
    )


@app.get("/pir/download")
def pir_download(request: Request, escalation: str | None = None):
    selected = _pir_report_for_escalation(escalation)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for escalation '{escalation}'.")
    incident = selected["incident"]
    cache_key = f"pir::{incident['id']}"
    cached_content = _get_cached_pir_pdf(cache_key)
    if cached_content is not None:
        filename = f"pir-{incident['id'].lower()}-full-report.pdf"
        return Response(
            content=cached_content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    source_url = str(request.base_url).rstrip("/") + f"/pir/print?escalation={selected['escalation']}"
    try:
        content = build_pir_pdf_wysiwyg(source_url)
    except Exception:
        try:
            content = build_pir_pdf_fallback(incident)
        except Exception:
            return RedirectResponse(url=f"/pir/print?escalation={selected['escalation']}", status_code=307)

    _set_cached_pir_pdf(cache_key, content)
    filename = f"pir-{incident['id'].lower()}-full-report.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
def _health_context(active: str, request: Request = None, **extra):
    keys = [item["key"] for item in HEALTH_NAV]
    idx = keys.index(active) if active in keys else 0
    section = HEALTH_NAV[idx]
    prev_page = None
    next_page = None
    if idx > 0:
        p = HEALTH_NAV[idx - 1]
        prev_page = {"href": p["href"], "label": p["label"]}
    if idx < len(HEALTH_NAV) - 1:
        n = HEALTH_NAV[idx + 1]
        next_page = {"href": n["href"], "label": n["label"]}
    
    # Get the logged-in user's email from the cookie and retrieve their tenant
    user_email = ""
    if request:
        user_email = request.cookies.get("user_email", "")
    
    # Calculate dynamic tenant with current health score
    if user_email:
        tenant = get_tenant_for_user(user_email)
    else:
        tenant = {
            "name": DEFAULT_TENANT["name"],
            "id": DEFAULT_TENANT["id"],
            "plan": DEFAULT_TENANT["plan"],
            "score": calculate_health_score(),
            "active_cases": len(HEALTH_CASES),
            "critical": sum(1 for case in HEALTH_CASES if case["priority"] == "critical"),
        }
    
    context = {
        "title": "MCS",
        "active": active,
        "section_title": section["label"],
        "health_nav": HEALTH_NAV,
        "prev_page": prev_page,
        "next_page": next_page,
        "tenant": tenant,
        "availability": AVAILABILITY,
        "cases": HEALTH_CASES,
        "journey": JOURNEY,
        "metrics": HEALTH_METRICS,
        "trends": HEALTH_TRENDS,
        "trend_summary": TREND_SUMMARY,
        "trend_notes": TREND_NOTES,
        "benefits": BENEFITS,
    }
    context.update(extra)
    return context


@app.get("/health", response_class=HTMLResponse)
async def health_exec(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_exec.html", context=_health_context("exec", request),
    )


@app.get("/health/metrics", response_class=HTMLResponse)
async def health_metrics(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_metrics.html", context=_health_context("metrics", request),
    )


@app.get("/health/trends", response_class=HTMLResponse)
async def health_trends(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_trends.html", context=_health_context("trends", request),
    )


@app.get("/health/value", response_class=HTMLResponse)
async def health_value(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_value.html", context=_health_context("value", request),
    )
