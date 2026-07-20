import io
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

from fastapi import FastAPI, Request, Form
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

HISTORY_TICKETS = [
    {"id": "TKT-1020", "subject": "Profile picture upload failing", "status": "resolved", "opened": "2026-06-28", "closed": "2026-07-01", "duration": "3 days"},
    {"id": "TKT-1015", "subject": "Two-factor auth code not working", "status": "closed", "opened": "2026-06-22", "closed": "2026-06-25", "duration": "3 days"},
    {"id": "TKT-1009", "subject": "Invoice PDF not generating", "status": "resolved", "opened": "2026-06-15", "closed": "2026-06-18", "duration": "3 days"},
    {"id": "TKT-1004", "subject": "Account locked after update", "status": "resolved", "opened": "2026-06-09", "closed": "2026-06-10", "duration": "1 day"},
    {"id": "TKT-0998", "subject": "Search results not returning data", "status": "closed", "opened": "2026-06-01", "closed": "2026-06-03", "duration": "2 days"},
    {"id": "TKT-0991", "subject": "Email notifications duplicating", "status": "resolved", "opened": "2026-05-25", "closed": "2026-05-27", "duration": "2 days"},
]

HISTORY_STATS = {"resolved": 4, "closed": 2, "avg_resolution": "2.3d", "this_month": 3}

CANCEL_STATS = {"cancellable": 5, "cancelled_month": 1, "avg_time": "2d"}


# ---- Support Dashboard (landing) data ----
NEWS = [
    {"date": "Jul 12", "title": "Ticket auto-routing engine updated â€” faster assignment to on-call teams", "tag": "Update", "tag_kind": "update"},
    {"date": "Jul 9", "title": "New: Ticket Timeline view now shows real-time SLA countdown", "tag": "Feature", "tag_kind": "feature"},
    {"date": "Jul 3", "title": "Post Incident Report template redesigned with root cause analysis fields", "tag": "Feature", "tag_kind": "feature"},
    {"date": "Jun 28", "title": "Planned maintenance: ticket portal downtime 02:00â€“04:00 UTC Jul 20", "tag": "Maintenance", "tag_kind": "maintenance"},
    {"date": "Jun 21", "title": "P1 escalation notifications now sent via Teams in addition to email", "tag": "Update", "tag_kind": "update"},
]

FAQS = [
    "How do I check the status of my open ticket?",
    "How do I set or change the priority of a ticket?",
    "What happens after I submit a Post Incident Report?",
    "How do SLA timers work on my tickets?",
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
    {"kind": "done", "title": "Case Created", "time": "Jun 14, 2024 10:00 AM", "desc": "Case opened by support team automatically via monitoring alert."},
    {"kind": "", "title": "Case Assigned", "time": "Jun 14, 2024 10:15 AM", "desc": "Assigned to Alex Martinez (L3 Systems Engineer)."},
    {"kind": "warning", "title": "\u26a0 No Updates Warning", "time": "Jun 15, 2024 10:00 PM", "desc": "System generated: Case has not been updated in 24+ hours."},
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
PIR_INCIDENT = {
    "service": "Azure API Gateway",
    "id": "INC-2026-8714",
    "date": "2026-07-10 14:03 UTC",
}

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
TENANT = {
    "name": "Northbridge Financial Group",
    "id": "TNT-004821",
    "plan": "Enterprise",
    "score": 87,
    "active_cases": 14,
    "critical": 2,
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
    {"kind": "pending", "name": "Case Resolved & Summary", "time": "Pending"},
]

HEALTH_METRICS = [
    {"label": "Avg Response Time", "value": "2.4h", "delta": "-12%", "dir": "up", "hint": "vs last 30d"},
    {"label": "Avg Resolution Time", "value": "18.6h", "delta": "-8%", "dir": "up", "hint": "vs last 30d"},
    {"label": "Critical Incident Count", "value": "2", "delta": "", "dir": "up", "hint": "this period"},
    {"label": "Recurring Issue Count", "value": "3", "delta": "+1%", "dir": "down", "hint": "vs last 30d"},
    {"label": "Active Monitoring Alerts", "value": "7", "delta": "-3%", "dir": "up", "hint": "vs last week"},
]

HEALTH_TRENDS = [
    {"month": "Feb", "inc": 4, "inc_w": 40, "rec": 1, "rec_w": 20, "health": 91, "res": 22, "res_w": 73},
    {"month": "Mar", "inc": 6, "inc_w": 60, "rec": 2, "rec_w": 40, "health": 89, "res": 20, "res_w": 67},
    {"month": "Apr", "inc": 3, "inc_w": 30, "rec": 1, "rec_w": 20, "health": 93, "res": 18, "res_w": 60},
    {"month": "May", "inc": 7, "inc_w": 70, "rec": 3, "rec_w": 60, "health": 88, "res": 21, "res_w": 70},
    {"month": "Jun", "inc": 9, "inc_w": 90, "rec": 4, "rec_w": 80, "health": 85, "res": 25, "res_w": 83},
    {"month": "Jul", "inc": 5, "inc_w": 50, "rec": 3, "rec_w": 60, "health": 87, "res": 19, "res_w": 63},
]

TREND_SUMMARY = [
    {"label": "Total Incidents", "value": "34", "delta": "\u25bc 44% vs Jun", "dir": "up", "hint": "Last 6 months"},
    {"label": "Recurring Issues", "value": "14", "delta": "\u25bc 1 vs Jun", "dir": "up", "hint": "Patterns tracked"},
    {"label": "Avg Health Score", "value": "89", "delta": "\u25b2 2 vs Jun", "dir": "up", "hint": "6-month average"},
    {"label": "Avg Resolution", "value": "21h", "delta": "\u25bc 6h vs Jun", "dir": "up", "hint": "Mean time to resolve"},
]

TREND_NOTES = [
    "Incident volume peaked in June (9) and has since dropped 44% to 5 in July.",
    "Health score dipped to 85 in June, then recovered to 87 in July.",
    "Average resolution time improved to 19h in July \u2014 the fastest in six months.",
    "Recurring issues remain the primary focus area, holding at 3 in July.",
]

BENEFITS = [
    {"icon": "\u26a1", "title": "Faster Mitigation", "desc": "Issues can be prioritized and addressed more quickly."},
    {"icon": "\U0001f501", "title": "Easier Access to Engineering Updates", "desc": "Customers gain visibility into engineering progress."},
    {"icon": "\U0001f6e1", "title": "Greater Visibility", "desc": "Full awareness of case status, escalation stage, and tenant health."},
    {"icon": "\U0001f4c8", "title": "Proactive Monitoring", "desc": "Earlier identification of recurring issues and potential risks."},
]


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"title": "MCS", "news": NEWS, "faqs": FAQS},
    )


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
        context={"title": "MCS", "news": NEWS, "faqs": FAQS},
    )


@app.post("/dashboard", response_class=HTMLResponse)
async def dashboard_post(request: Request, email: str = Form("")):
    response = templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"title": "MCS", "news": NEWS, "faqs": FAQS},
    )
    if email:
        response.set_cookie("user_email", email, httponly=False, samesite="lax")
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
            "desc": "Exchange connectivity restored; case resolution finalized.",
        })
    return timeline


# Assemble the case dict for the current escalation stage (0 = not requested,
# 1-3 = escalation in progress, 4 = resolved).
def build_portal_case(stage=0, impact=None):
    stage = max(0, min(stage, MAX_STAGE))
    resolved = stage >= MAX_STAGE
    case = dict(CASE)
    case["status"] = "Resolved" if resolved else "In Progress"
    case["resolved"] = resolved
    case["requested"] = stage >= 1
    case["stage"] = stage
    case["max_stage"] = MAX_STAGE
    case["impact"] = impact or ""
    return case


@app.get("/portal/case", response_class=HTMLResponse)
async def portal_case(request: Request, stage: int = 0, impact: str | None = None):
    case = build_portal_case(stage, impact)
    return templates.TemplateResponse(
        request=request,
        name="portal_case.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cases / EX-2024-0892",
            "case": case,
            "timeline": build_timeline(case["stage"], impact),
            "escalation": build_escalation(case["stage"]) if case["requested"] else [],
            "quick_info": QUICK_INFO,
        },
    )


# Submit an escalation request, then redirect into the in-progress flow (stage 1).
@app.post("/portal/case/escalate")
async def portal_case_escalate(request: Request, impact: str = Form("critical")):
    return RedirectResponse(url=f"/portal/case?stage=1&impact={impact}", status_code=303)


@app.get("/portal", response_class=HTMLResponse)
async def portal_timeline(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_timeline.html",
        context={
            "title": "MCS",
            "breadcrumb": "Ticket Timeline",
            "tickets": ACTIVE_TICKETS,
            "stats": ACTIVE_STATS,
        },
    )


@app.get("/portal/history", response_class=HTMLResponse)
async def portal_history(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_history.html",
        context={
            "title": "MCS",
            "breadcrumb": "Ticket History",
            "tickets": HISTORY_TICKETS,
            "stats": HISTORY_STATS,
        },
    )


@app.get("/portal/cancel", response_class=HTMLResponse)
async def portal_cancel(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="portal_cancel.html",
        context={
            "title": "MCS",
            "breadcrumb": "Cancel a Ticket",
            "tickets": ACTIVE_TICKETS,
            "stats": CANCEL_STATS,
        },
    )


@app.get("/report", response_class=HTMLResponse)
async def report(request: Request):
    return templates.TemplateResponse(
        request=request, name="report.html", context={"title": "MCS"},
    )


FAQS = [
    {
        "q": "What is Microsoft Critical Services 365?",
        "a": "Microsoft Critical Services 365 is a premium support offering that provides "
             "proactive monitoring, rapid incident response, and dedicated engineering support "
             "for your most business-critical Microsoft workloads.",
    },
    {
        "q": "How do I report an issue?",
        "a": "Select \"Report an Issue\" from the dashboard or the button below. Provide the "
             "affected service, a description, and a severity so our team can triage it quickly.",
    },
    {
        "q": "How do I request a priority escalation?",
        "a": "Open the case in the Cases portal and choose \"Request Priority Escalation\". "
             "An engineer will review the request and update the escalation status on the case.",
    },
    {
        "q": "Where can I find a Post-Incident Report (PIR)?",
        "a": "Completed PIRs are available from the PIR section in the top navigation. Each report "
             "includes an overview, customer impact, detection timeline, and remediation actions.",
    },
    {
        "q": "What is the Tenant Health Report?",
        "a": "The Tenant Health Report gives an executive view of service health, case activity, "
             "adoption metrics, historical trends, and the value delivered across your tenant.",
    },
    {
        "q": "What are the standard response times?",
        "a": "Response targets depend on severity: Sev A critical issues receive a response within "
             "15 minutes, Sev B within 2 hours, and Sev C within one business day.",
    },
]


@app.get("/faq", response_class=HTMLResponse)
async def faq(request: Request):
    return templates.TemplateResponse(
        request=request, name="faq.html", context={"title": "MCS", "faqs": FAQS},
    )


@app.post("/report", response_class=HTMLResponse)
async def report_post(request: Request):
    return templates.TemplateResponse(
        request=request, name="report.html", context={"title": "MCS"},
    )


def _pir_context(active: str, **extra):
    context = {
        "title": "MCS",
        "incident": PIR_INCIDENT,
        "active": active,
    }
    context.update(extra)
    return context


def _pir_print_context(pdf_mode: bool = False):
    return {
        "title": "MCS",
        "incident": PIR_INCIDENT,
        "immediate_actions": PIR_IMMEDIATE_ACTIONS,
        "prevention": PIR_PREVENTION,
        "pdf_mode": pdf_mode,
        "print_pages": [
            {"section": "overview", "active": "overview"},
            {"section": "impact", "active": "impact"},
            {"section": "detection", "active": "detection"},
            {"section": "actions", "active": "actions"},
        ],
    }

def build_pir_pdf_wysiwyg(source_url: str) -> bytes:
    if EDGE_PATH is None:
        raise RuntimeError("Microsoft Edge is not available for PDF rendering.")

    parsed_source = urllib.parse.urlsplit(source_url)
    source_root = f"{parsed_source.scheme}://{parsed_source.netloc}"
    query = urllib.parse.parse_qs(parsed_source.query)
    pdf_mode = query.get("pdf", ["0"])[0] == "1"

    with tempfile.TemporaryDirectory() as temp_dir:
        pdf_path = Path(temp_dir) / "pir-report.pdf"
        profile_dir = Path(temp_dir) / "edge-profile"
        html_path = Path(temp_dir) / "pir-report.html"

        html = urllib.request.urlopen(source_url, timeout=30).read().decode("utf-8")
        html = html.replace('href="/', f'href="{source_root}/')
        html = html.replace('src="/', f'src="{source_root}/')
        if pdf_mode:
            html = re.sub(r'\s+href="[^"]*"', "", html)
            html = re.sub(r'\s+onclick="[^"]*"', "", html)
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


def build_pir_pdf_fallback() -> bytes:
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

    pdf.setTitle(f"PIR {PIR_INCIDENT['id']}")
    pdf.setFont("Helvetica-Bold", 14)
    line("Post-Incident Report", 20)

    pdf.setFont("Helvetica", 11)
    line(f"Service: {PIR_INCIDENT['service']}")
    line(f"Incident ID: {PIR_INCIDENT['id']}")
    line(f"Date: {PIR_INCIDENT['date']}", 22)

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
async def pir_overview(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_overview.html",
        context=_pir_context("overview"),
    )


@app.get("/pir/impact", response_class=HTMLResponse)
async def pir_impact(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_impact.html",
        context=_pir_context("impact"),
    )


@app.get("/pir/detection", response_class=HTMLResponse)
async def pir_detection(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_detection.html",
        context=_pir_context("detection"),
    )


@app.get("/pir/actions", response_class=HTMLResponse)
async def pir_actions(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_actions.html",
        context=_pir_context(
            "actions",
            immediate_actions=PIR_IMMEDIATE_ACTIONS,
            prevention=PIR_PREVENTION,
        ),
    )


@app.get("/pir/base", response_class=HTMLResponse)
async def pir_base_preview(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pir_base.html",
        context=_pir_context("overview"),
    )


@app.get("/pir/print", response_class=HTMLResponse)
async def pir_print(request: Request, pdf: int = 0):
    return templates.TemplateResponse(
        request=request,
        name="pir_print.html",
        context=_pir_print_context(pdf_mode=bool(pdf)),
    )


@app.get("/pir/download")
def pir_download(request: Request):
    try:
        cache_key = f"pir::{PIR_INCIDENT['id']}::pdfv2"
        cached_content = _get_cached_pir_pdf(cache_key)
        if cached_content is not None:
            filename = f"pir-{PIR_INCIDENT['id'].lower()}-full-report.pdf"
            return Response(
                content=cached_content,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        source_url = str(request.base_url).rstrip("/") + "/pir/print?pdf=1"
        try:
            content = build_pir_pdf_wysiwyg(source_url)
        except Exception:
            content = build_pir_pdf_fallback()

        _set_cached_pir_pdf(cache_key, content)
        filename = f"pir-{PIR_INCIDENT['id'].lower()}-full-report.pdf"
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception:
        return templates.TemplateResponse(
            request=request,
            name="pir_print.html",
            context=_pir_print_context(pdf_mode=True),
        )


def _health_context(active: str):
    return {
        "title": "MCS",
        "active": active,
        "tenant": TENANT,
        "availability": AVAILABILITY,
        "cases": HEALTH_CASES,
        "journey": JOURNEY,
        "metrics": HEALTH_METRICS,
        "trends": HEALTH_TRENDS,
        "trend_summary": TREND_SUMMARY,
        "trend_notes": TREND_NOTES,
        "benefits": BENEFITS,
    }

@app.get("/health", response_class=HTMLResponse)
async def health(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_exec.html", context=_health_context("exec"),
    )


@app.get("/health/service", response_class=HTMLResponse)
async def health_service(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_service.html", context=_health_context("service"),
    )


@app.get("/health/cases", response_class=HTMLResponse)
async def health_cases(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_cases.html", context=_health_context("cases"),
    )


@app.get("/health/journey", response_class=HTMLResponse)
async def health_journey(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_journey.html", context=_health_context("journey"),
    )


@app.get("/health/metrics", response_class=HTMLResponse)
async def health_metrics(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_metrics.html", context=_health_context("metrics"),
    )


@app.get("/health/trends", response_class=HTMLResponse)
async def health_trends(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_trends.html", context=_health_context("trends"),
    )


@app.get("/health/value", response_class=HTMLResponse)
async def health_value(request: Request):
    return templates.TemplateResponse(
        request=request, name="health_value.html", context=_health_context("value"),
    )
