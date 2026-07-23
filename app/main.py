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


# ---- Sample data for the Support Portal screens ----
ACTIVE_TICKETS = [
    {"id": "TKT-1042", "subject": "Login page not loading", "status": "in_progress", "priority": "high", "opened": "2026-07-10"},
    {"id": "TKT-1039", "subject": "Password reset email not received", "status": "open", "priority": "medium", "opened": "2026-07-09"},
    {"id": "TKT-1035", "subject": "Dashboard charts missing on mobile", "status": "in_progress", "priority": "low", "opened": "2026-07-08"},
    {"id": "TKT-1031", "subject": "Export to CSV throws an error", "status": "open", "priority": "high", "opened": "2026-07-07"},
    {"id": "TKT-1028", "subject": "Notification bell not dismissing", "status": "open", "priority": "low", "opened": "2026-07-06"},
]

ACTIVE_STATS = {"total_open": 3, "in_progress": 2, "high_priority": 2, "avg_age": "4d"}

# Ticket IDs the user has cancelled this session; filtered out of active views.
CANCELLED_TICKET_IDS = set()


# Active tickets minus any the user has cancelled.
def get_active_tickets():
    return [t for t in ACTIVE_TICKETS if t["id"] not in CANCELLED_TICKET_IDS]

HISTORY_TICKETS = [
    {"id": "TKT-1042", "subject": "Login page not loading", "status": "resolved", "opened": "2026-07-10", "closed": "2026-07-11", "duration": "1 day"},
    {"id": "TKT-1039", "subject": "Password reset email not received", "status": "resolved", "opened": "2026-07-09", "closed": "2026-07-10", "duration": "1 day"},
    {"id": "TKT-1031", "subject": "Export to CSV throws an error", "status": "closed", "opened": "2026-07-07", "closed": "2026-07-08", "duration": "1 day"},
    {"id": "TKT-1020", "subject": "Profile picture upload failing", "status": "resolved", "opened": "2026-06-28", "closed": "2026-07-01", "duration": "3 days"},
    {"id": "TKT-1015", "subject": "Two-factor auth code not working", "status": "closed", "opened": "2026-06-22", "closed": "2026-06-25", "duration": "3 days"},
    {"id": "TKT-1009", "subject": "Invoice PDF not generating", "status": "resolved", "opened": "2026-06-15", "closed": "2026-06-18", "duration": "3 days"},
    {"id": "TKT-1004", "subject": "Account locked after update", "status": "resolved", "opened": "2026-06-09", "closed": "2026-06-10", "duration": "1 day"},
    {"id": "TKT-0998", "subject": "Search results not returning data", "status": "closed", "opened": "2026-06-01", "closed": "2026-06-03", "duration": "2 days"},
    {"id": "TKT-0991", "subject": "Email notifications duplicating", "status": "resolved", "opened": "2026-05-25", "closed": "2026-05-27", "duration": "2 days"},
]

HISTORY_STATS = {"resolved": 6, "closed": 3, "avg_resolution": "1.9d", "this_month": 6}

CANCEL_STATS = {"cancellable": 5, "cancelled_month": 1, "avg_time": "2d"}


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
CASE = {
    "id": "EX-2024-0892",
    "title": "Exchange Outage",
    "severity": "SEV 1",
    "status": "In Progress",
    "priority": "Sev 1",
    "owner": "Alex Martinez",
    "description": "Multiple users reporting inability to send or receive emails. Exchange server showing connectivity errors across APAC region. Internal team is investigating backend replication issues.",
    "last_updated": "36 hrs ago",
    "created": "Jun 14, 2024",
    "affected": "2,400+",
}

CASE_TIMELINE = [
    {"kind": "done", "title": "Escalation Created", "time": "Jun 14, 2024 10:00 AM", "desc": "Escalation opened by support team automatically via monitoring alert."},
    {"kind": "", "title": "Escalation Assigned", "time": "Jun 14, 2024 10:15 AM", "desc": "Assigned to Alex Martinez (L3 Systems Engineer)."},
    {"kind": "warning", "title": "No Updates Warning", "time": "Jun 15, 2024 10:00 PM", "desc": "System generated: Escalation has not been updated in 24+ hours."},
]

ESCALATION = [
    {"kind": "done", "label": "Requested", "time": "10:32 AM"},
    {"kind": "done", "label": "Routed to Engineering", "time": "10:35 AM"},
    {"kind": "current", "label": "In Progress", "time": "10:40 AM"},
    {"kind": "pending", "label": "Completed", "time": "â€”"},
]

QUICK_INFO = {
    "Product": "Microsoft Exchange",
    "Environment": "Production",
    "Region": "APAC",
    "Contract": "Premier Support",
}


# ---- Post-Incident Report data ----
PIR_REPORTS = [
    {
        "ticket": "TKT-1042",
        "customer": "Northbridge Financial Group",
        "contact": "jane.cooper@contoso.com",
        "opened": "2026-07-10 14:01 UTC",
        "incident": {
            "service": "Azure API Gateway",
            "id": "INC-2026-8714",
            "date": "2026-07-10 14:03 UTC",
        },
        "severity": "SEV 2",
        "status": "Resolved",
        "region": "East US",
        "impacted": "~84,000 users",
        "duration": "41 minutes",
        "summary": "Sign-in requests were blocked by a zero-value request-limit setting.",
        "details": {
            "affected_services": "Azure API Gateway, Auth Service - East US",
            "timeline_summary": "Monitoring detected the issue within minutes, rollback started at 14:09 UTC, and service recovered by 14:46 UTC.",
            "customer_experience": "Users in East US could not sign in to Teams, OneDrive, and Outlook during the incident window.",
            "business_impact": "Sign-in disruptions affected business-hour productivity and delayed collaboration workflows.",
            "time_to_detect": "4 minutes",
            "time_to_resolve": "41 minutes",
            "detection_method": "Automated error-rate monitoring alerted the on-call engineer.",
            "reported_by": "On-call engineer via monitoring alert and customer escalation.",
            "fix_steps": "The team identified the faulty configuration and rolled back the deployment safely.",
            "customer_comms": "An advisory was posted in Service Health and account teams shared updates with impacted customers.",
            "simple_explanation": "A sign-in gateway limit was accidentally set to zero, which blocked all requests.",
            "cause": "A configuration value was set to zero and bypassed pre-deployment validation.",
            "fix": "Rollback to a validated gateway configuration and verification checks.",
            "worse_factors": [
                "No guardrail for zero-value gateway limits.",
                "Validation rules did not block the risky config.",
                "Deployment review checklist missed this scenario.",
            ],
            "trace_steps": [
                "Sign-in failures spiked in East US.",
                "Gateway logs pointed to rejected requests.",
                "Config diff identified a zero request-limit value.",
                "Rollback restored healthy authentication traffic.",
            ],
        },
    },
    {
        "ticket": "TKT-1039",
        "customer": "Fabrikam Retail",
        "contact": "maria.chen@fabrikam.com",
        "opened": "2026-07-08 09:10 UTC",
        "incident": {
            "service": "Microsoft 365 Identity",
            "id": "INC-2026-8642",
            "date": "2026-07-08 09:17 UTC",
        },
        "severity": "SEV 3",
        "status": "Resolved",
        "region": "North America",
        "impacted": "~12,600 users",
        "duration": "27 minutes",
        "summary": "Password reset mail queue delays caused OTP and reset messages to arrive late.",
        "details": {
            "affected_services": "Microsoft 365 Identity, Password Reset Mail Queue",
            "timeline_summary": "Queue saturation was detected quickly, mail workers were scaled up, and backlog cleared in under half an hour.",
            "customer_experience": "Users requesting password resets saw delayed OTP and reset emails.",
            "business_impact": "Helpdesk load increased due to login recovery delays across multiple customer teams.",
            "time_to_detect": "3 minutes",
            "time_to_resolve": "27 minutes",
            "detection_method": "Mailbox delivery latency alerts triggered as queue processing time rose.",
            "reported_by": "Identity SRE and support desk escalations.",
            "fix_steps": "Engineers increased worker capacity, rebalanced queue partitions, and replayed delayed jobs.",
            "customer_comms": "Customers were informed via Service Health and direct admin-center messaging.",
            "simple_explanation": "Reset emails were delayed because the delivery queue became overloaded.",
            "cause": "A burst of reset requests exceeded queue worker capacity after a traffic spike.",
            "fix": "Scale-out of queue processors and capacity threshold tuning.",
            "worse_factors": [
                "Queue auto-scale threshold was too conservative.",
                "Alert thresholds focused on failures, not latency.",
                "Retry burst amplified queue pressure.",
            ],
            "trace_steps": [
                "Reset requests increased sharply.",
                "Queue depth and latency crossed alert thresholds.",
                "Worker pool was scaled and partition ownership rebalanced.",
                "Queued messages drained and normal latency returned.",
            ],
        },
    },
    {
        "ticket": "TKT-1031",
        "customer": "Wingtip Logistics",
        "contact": "ops@wingtiplogistics.com",
        "opened": "2026-07-05 18:30 UTC",
        "incident": {
            "service": "Power BI Export Service",
            "id": "INC-2026-8518",
            "date": "2026-07-05 18:42 UTC",
        },
        "severity": "SEV 2",
        "status": "Mitigated",
        "region": "Global",
        "impacted": "Enterprise export jobs",
        "duration": "1 hour 6 minutes",
        "summary": "A backend package mismatch caused CSV export jobs to fail with a 500 response.",
        "details": {
            "affected_services": "Power BI Export Service, Reporting API",
            "timeline_summary": "Error rates rose after deployment, rollback reduced failures, and a patched build completed mitigation.",
            "customer_experience": "Customers saw export failures while generating CSV reports from dashboards.",
            "business_impact": "Operations and finance teams were temporarily blocked from scheduled reporting workflows.",
            "time_to_detect": "6 minutes",
            "time_to_resolve": "1 hour 6 minutes",
            "detection_method": "API 500-rate alarms fired after export worker rollout.",
            "reported_by": "Observability alerts and customer incident tickets.",
            "fix_steps": "The release was rolled back, dependency versions were pinned, and failed exports were replayed.",
            "customer_comms": "Status updates were posted to Service Health with follow-up guidance for export retries.",
            "simple_explanation": "A dependency mismatch in the export backend caused report generation failures.",
            "cause": "Incompatible package versions were deployed to export worker nodes.",
            "fix": "Rollback and republish with pinned compatible dependencies.",
            "worse_factors": [
                "Dependency contract checks were incomplete.",
                "Canary traffic did not include large export workloads.",
                "Retry behavior increased load on unhealthy workers.",
            ],
            "trace_steps": [
                "Export API 500 errors increased after deploy.",
                "Error traces identified dependency mismatch on worker startup.",
                "Rollback restored baseline success rates.",
                "Patched build redeployed with version pinning.",
            ],
        },
    },
]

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
    {"key": "value", "label": "Customer Value", "icon": "&#127894;", "href": "/health/value"},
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
            "tickets": get_active_tickets(),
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
            "tickets": get_active_tickets(),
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


# Build the case timeline, appending escalation events based on the stage.
def build_timeline(stage, impact):
    timeline = list(CASE_TIMELINE)
    if stage >= 1:
        label = (impact or "critical").capitalize()
        timeline.append({
            "kind": "done", "title": "Escalation Requested", "time": "Jun 16, 2024 10:32 AM",
            "desc": f"Escalation submitted to Engineering ({label} impact).",
        })
    if stage >= MAX_STAGE:
        timeline.append({
            "kind": "done", "title": "Issue Resolved", "time": "Jun 16, 2024 11:52 AM",
            "desc": "Exchange connectivity restored; escalation resolution finalized.",
        })
    return timeline


# Assemble the case dict for the current escalation stage (0 = not requested,
# 1-3 = escalation in progress, 4 = resolved). When a ticket is supplied, the
# case reflects that ticket's id/subject/priority/status instead of the sample.
def build_portal_case(stage=0, impact=None, ticket=None):
    stage = max(0, min(stage, MAX_STAGE))
    resolved = stage >= MAX_STAGE
    case = dict(CASE)
    case["status"] = "Resolved" if resolved else "In Progress"
    case["resolved"] = resolved
    case["requested"] = stage >= 1
    case["stage"] = stage
    case["max_stage"] = MAX_STAGE
    case["impact"] = impact or ""
    if ticket:
        case["id"] = ticket["id"]
        case["title"] = ticket["subject"]
        case["priority"] = ticket["priority"].capitalize()
        case["description"] = ticket["subject"]
        case["created"] = ticket["opened"]
        if not resolved:
            case["status"] = "In Progress" if ticket["status"] == "in_progress" else "Open"
    return case


@app.get("/portal/case", response_class=HTMLResponse)
async def portal_case(request: Request, stage: int = 0, impact: str | None = None, ticket: str | None = None):
    ticket_obj = next((t for t in ACTIVE_TICKETS if t["id"] == ticket), None)
    case = build_portal_case(stage, impact, ticket_obj)
    return templates.TemplateResponse(
        request=request,
        name="portal_case.html",
        context={
            "title": "MCS",
            "breadcrumb": "Escalations / " + case["id"],
            "case": case,
            "timeline": build_timeline(case["stage"], impact),
            "escalation": build_escalation(case["stage"]) if case["requested"] else [],
            "quick_info": QUICK_INFO,
        },
    )


# Submit an escalation request, then redirect into the in-progress flow (stage 1).
@app.post("/portal/case/escalate")
async def portal_case_escalate(request: Request, impact: str = Form("critical"), ticket: str = Form("")):
    url = f"/portal/case?stage=1&impact={impact}"
    if ticket:
        url += f"&ticket={ticket}"
    return RedirectResponse(url=url, status_code=303)


@app.get("/portal", response_class=HTMLResponse)
async def portal_timeline(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_timeline.html",
        context={
            "title": "MCS",
            "breadcrumb": "Escalation Timeline",
            "tickets": get_active_tickets(),
            "stats": ACTIVE_STATS,
        },
    )


# Show the Create a Ticket form.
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


# Handle the Create a Ticket submission and show a confirmation with a new ticket id.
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
    new_ticket_id = "TCK-" + hashlib.sha1(f"{subject}{time.time()}".encode()).hexdigest()[:6].upper()
    return templates.TemplateResponse(
        request=request,
        name="portal_new.html",
        context={
            "title": "MCS",
            "breadcrumb": "Create an Escalation",
            "submitted": True,
            "new_ticket_id": new_ticket_id,
        },
    )


@app.get("/portal/history", response_class=HTMLResponse)
async def portal_history(request: Request):
    return RedirectResponse(url="/portal", status_code=302)


@app.get("/portal/cancel", response_class=HTMLResponse)
async def portal_cancel(request: Request, ticket: str | None = None):
    active_tickets = get_active_tickets()
    active_ticket_ids = {t["id"] for t in active_tickets}
    selected_ticket = ticket if ticket in active_ticket_ids else None
    visible_tickets = [t for t in active_tickets if t["id"] == selected_ticket] if selected_ticket else active_tickets
    return templates.TemplateResponse(
        request=request,
        name="portal_cancel.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cancel an Escalation",
            "tickets": visible_tickets,
            "stats": CANCEL_STATS,
            "selected_ticket": selected_ticket,
        },
    )


# Handle a cancellation: remove the ticket from active views and confirm.
@app.post("/portal/cancel", response_class=HTMLResponse)
async def portal_cancel_submit(request: Request, ticket: str = Form("")):
    if ticket:
        CANCELLED_TICKET_IDS.add(ticket)
    return templates.TemplateResponse(
        request=request,
        name="portal_cancel.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cancel an Escalation",
            "tickets": get_active_tickets(),
            "stats": CANCEL_STATS,
            "cancelled_id": ticket,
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


def _pir_report_for_ticket(ticket: str | None):
    if ticket:
        for report in PIR_REPORTS:
            if report["ticket"] == ticket:
                return report
        return None
    return PIR_REPORTS[0]


def _pir_context(active: str, ticket: str | None = None, **extra):
    selected = _pir_report_for_ticket(ticket)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for ticket '{ticket}'.")
    context = {
        "title": "MCS",
        "incident": selected["incident"],
        "active": active,
        "ticket": selected["ticket"],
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
async def pir_ticket_list(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_index.html",
        context={
            "title": "MCS",
            "pir_reports": PIR_REPORTS,
        },
    )


@app.get("/pir/overview", response_class=HTMLResponse)
async def pir_overview(request: Request, ticket: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_overview.html",
        context=_pir_context("overview", ticket=ticket),
    )


@app.get("/pir/impact", response_class=HTMLResponse)
async def pir_impact(request: Request, ticket: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_impact.html",
        context=_pir_context("impact", ticket=ticket),
    )


@app.get("/pir/detection", response_class=HTMLResponse)
async def pir_detection(request: Request, ticket: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_detection.html",
        context=_pir_context("detection", ticket=ticket),
    )


@app.get("/pir/actions", response_class=HTMLResponse)
async def pir_actions(request: Request, ticket: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_actions.html",
        context=_pir_context(
            "actions",
            ticket=ticket,
            immediate_actions=PIR_IMMEDIATE_ACTIONS,
            prevention=PIR_PREVENTION,
        ),
    )


@app.get("/pir/base", response_class=HTMLResponse)
async def pir_base_preview(request: Request, ticket: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="pir_base.html",
        context=_pir_context("overview", ticket=ticket),
    )


@app.get("/pir/print", response_class=HTMLResponse)
async def pir_print(request: Request, ticket: str | None = None):
    selected = _pir_report_for_ticket(ticket)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for ticket '{ticket}'.")
    return templates.TemplateResponse(
        request=request,
        name="pir_print.html",
        context={
            "title": "MCS",
            "ticket": selected["ticket"],
            "incident": selected["incident"],
            "report_meta": selected,
            "immediate_actions": PIR_IMMEDIATE_ACTIONS,
            "prevention": PIR_PREVENTION,
            "active": "overview",
        },
    )


@app.get("/pir/download")
def pir_download(request: Request, ticket: str | None = None):
    selected = _pir_report_for_ticket(ticket)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"No PIR is available for ticket '{ticket}'.")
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

    source_url = str(request.base_url).rstrip("/") + f"/pir/print?ticket={selected['ticket']}"
    try:
        content = build_pir_pdf_wysiwyg(source_url)
    except Exception:
        try:
            content = build_pir_pdf_fallback(incident)
        except Exception:
            return RedirectResponse(url=f"/pir/print?ticket={selected['ticket']}", status_code=307)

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


@app.get("/health/service", response_class=HTMLResponse)
async def health_service(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_service.html", context=_health_context("service", request),
    )
