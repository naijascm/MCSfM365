import io
import textwrap

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

app = FastAPI()

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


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
    {"date": "Jul 12", "title": "Ticket auto-routing engine updated — faster assignment to on-call teams", "tag": "Update", "tag_kind": "update"},
    {"date": "Jul 9", "title": "New: Ticket Timeline view now shows real-time SLA countdown", "tag": "Feature", "tag_kind": "feature"},
    {"date": "Jul 3", "title": "Post Incident Report template redesigned with root cause analysis fields", "tag": "Feature", "tag_kind": "feature"},
    {"date": "Jun 28", "title": "Planned maintenance: ticket portal downtime 02:00–04:00 UTC Jul 20", "tag": "Maintenance", "tag_kind": "maintenance"},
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
    {"kind": "pending", "label": "Completed", "time": "—"},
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
    {"id": "CAS-18842", "title": "Data Sync Service outage — batch reconciliation blocked", "priority": "critical", "prio_kind": "high", "status": "Engineering Investigation", "status_kind": "open", "team": "Platform Reliability", "updated": "2h ago"},
    {"id": "CAS-18819", "title": "Payment authorization intermittent 503 errors", "priority": "critical", "prio_kind": "high", "status": "Mitigation", "status_kind": "danger", "team": "Payments Engineering", "updated": "5h ago"},
    {"id": "CAS-18801", "title": "Reporting Engine slow query on large date-range exports", "priority": "high", "prio_kind": "medium", "status": "Routed to Designated Team", "status_kind": "danger", "team": "Data Platform", "updated": "1d ago"},
    {"id": "CAS-18790", "title": "Notification Gateway delivery delays exceeding 30 seconds", "priority": "high", "prio_kind": "medium", "status": "Triaged", "status_kind": "warning", "team": "Messaging Services", "updated": "2d ago"},
    {"id": "CAS-18776", "title": "Auth token refresh race condition under concurrent load", "priority": "medium", "prio_kind": "low", "status": "Engineering Investigation", "status_kind": "open", "team": "Identity & Access", "updated": "3d ago"},
    {"id": "CAS-18720", "title": "Monthly statement PDF generation intermittent failure", "priority": "medium", "prio_kind": "low", "status": "Open", "status_kind": "open", "team": "Document Services", "updated": "5d ago"},
    {"id": "CAS-18698", "title": "Audit log ingestion lag exceeding 15 minutes", "priority": "low", "prio_kind": "low", "status": "Open", "status_kind": "open", "team": "Observability", "updated": "6d ago"},
]

JOURNEY = [
    {"kind": "done", "name": "Issue Identified", "time": "Jul 11 · 14:22"},
    {"kind": "done", "name": "Triaged", "time": "Jul 11 · 14:48"},
    {"kind": "done", "name": "Routed to Designated Team", "time": "Jul 11 · 15:05"},
    {"kind": "current", "name": "Engineering Investigation", "time": "Jul 11 · 17:30"},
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

BENEFITS = [
    {"icon": "\u26a1", "title": "Faster Mitigation", "desc": "Issues can be prioritized and addressed more quickly."},
    {"icon": "\U0001f501", "title": "Easier Access to Engineering Updates", "desc": "Customers gain visibility into engineering progress."},
    {"icon": "\U0001f6e1", "title": "Greater Visibility", "desc": "Full awareness of case status, escalation stage, and tenant health."},
    {"icon": "\U0001f4c8", "title": "Proactive Monitoring", "desc": "Earlier identification of recurring issues and potential risks."},
]


def _initials(email: str) -> str:
    name = (email or "").split("@")[0]
    letters = [c for c in name if c.isalpha()]
    if not letters:
        return "MCS"
    return (letters[0] + (letters[1] if len(letters) > 1 else "")).upper()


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
    email = request.cookies.get("user_email", "")
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"title": "MCS", "news": NEWS, "faqs": FAQS,
                 "user_email": email, "user_initials": _initials(email)},
    )


@app.post("/dashboard", response_class=HTMLResponse)
async def dashboard_post(request: Request, email: str = Form("")):
    response = templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"title": "MCS", "news": NEWS, "faqs": FAQS,
                 "user_email": email, "user_initials": _initials(email)},
    )
    if email:
        response.set_cookie("user_email", email, httponly=False, samesite="lax")
    return response


def _escalation_steps(stage: int, requested: bool):
    if not requested:
        return []

    max_stage = len(ESCALATION) - 1
    current_stage = max(0, min(stage, max_stage))
    steps = []
    for index, item in enumerate(ESCALATION):
        kind = "pending"
        if index < current_stage:
            kind = "done"
        elif index == current_stage:
            kind = "done" if current_stage >= max_stage else "current"
        steps.append({**item, "kind": kind})
    return steps


def _case_context(stage: int = 0, impact: str = "critical", requested: bool = False, escalated: bool = False):
    max_stage = len(ESCALATION) - 1
    current_stage = max(0, min(stage, max_stage))
    has_request = requested or escalated or current_stage > 0
    resolved = has_request and current_stage >= max_stage
    case = dict(CASE)
    case.update(
        {
            "stage": current_stage,
            "max_stage": max_stage,
            "impact": impact,
            "requested": has_request,
            "resolved": resolved,
            "status": "Resolved" if resolved else ("Engineering Investigation" if has_request else CASE["status"]),
        }
    )
    return {
        "title": "MCS",
        "breadcrumb": "Cases / EX-2024-0892",
        "case": case,
        "timeline": CASE_TIMELINE,
        "escalation": _escalation_steps(current_stage, has_request),
        "quick_info": QUICK_INFO,
        "escalated": escalated,
    }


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
async def portal_case(
    request: Request,
    stage: int = 0,
    impact: str | None = None,
    escalated: int = 0,
):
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
            "escalated": bool(escalated),
        },
    )


# Submit an escalation request, then redirect into the in-progress flow (stage 1).
@app.post("/portal/case/escalate")
@app.post("/portal/case", response_class=HTMLResponse)
async def portal_case_escalate(
    request: Request,
    reason: str = Form(""),
    notes: str = Form(""),
    impact: str = Form("critical"),
):
    return RedirectResponse(url=f"/portal/case?stage=1&impact={impact}&escalated=1", status_code=303)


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

def build_pir_pdf() -> bytes:
    sections = [
        {
            "title": "Incident Overview (1 / 4)",
            "lead": "A plain-language summary of what happened and when.",
            "items": [
                "Incident ID: INC-2026-8714",
                "Date & Time: 2026-07-10 14:03 UTC",
                "Severity: SEV 2 - High",
                "Affected Services: Azure API Gateway, Auth Service - East US region",
                "Users affected: ~84,000 in East US",
                "Duration: 41 minutes",
                "Status: Resolved",
            ],
        },
        {
            "title": "Customer Impact (2 / 4)",
            "lead": "What customers experienced and how long it lasted.",
            "items": [
                "Users in East US could not sign in and saw errors in Teams and OneDrive.",
                "Customers affected: ~84,000 users in East US.",
                "Impact window: 2:05 PM - 2:46 PM UTC (41 minutes).",
                "Business effect: meeting and file-sync disruption; no data loss.",
            ],
        },
        {
            "title": "Detection and Root Cause (3 / 4)",
            "lead": "How the team identified and resolved the issue.",
            "items": [
                "Automated monitoring detected elevated sign-in failures.",
                "The faulty update was identified within 4 minutes.",
                "Root cause: misconfigured gateway request-limit setting.",
                "Mitigation: rollback completed and service restored by 2:46 PM UTC.",
                "Contributing factors: no zero-value guardrail; test did not mirror production traffic.",
            ],
        },
        {
            "title": "Actions and Prevention (4 / 4)",
            "lead": "Immediate and long-term recommendations.",
            "items": [
                "Immediate actions are listed below.",
            ],
            "include_actions": True,
        },
    ]

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    _width, height = letter
    y = height - 56

    def draw_line(text: str, size: int = 11, gap: int = 16):
        nonlocal y
        pdf.setFont("Helvetica", size)
        pdf.drawString(54, y, text)
        y -= gap

    def draw_wrapped(text: str, size: int = 11, width_chars: int = 96, gap: int = 16):
        nonlocal y
        pdf.setFont("Helvetica", size)
        for line in textwrap.wrap(text, width=width_chars):
            if y < 72:
                pdf.showPage()
                y = height - 56
                pdf.setFont("Helvetica", size)
            pdf.drawString(54, y, line)
            y -= gap

    draw_line("Post-Incident Report", size=18, gap=24)
    draw_line(f"Incident ID: {PIR_INCIDENT['id']}")
    draw_line(f"Service: {PIR_INCIDENT['service']}")
    draw_line(f"Date: {PIR_INCIDENT['date']}")

    for index, section in enumerate(sections):
        if index > 0:
            pdf.showPage()
            y = height - 56

        y -= 6
        draw_line(section["title"], size=13, gap=22)
        draw_wrapped(section["lead"], size=11, gap=18)
        y -= 4

        for item in section["items"]:
            draw_wrapped(f"- {item}")

        if section.get("include_actions"):
            y -= 8
            draw_line("Immediate actions", size=12, gap=18)
            for item in PIR_IMMEDIATE_ACTIONS:
                draw_wrapped(f"- {item['title']}: {item['desc']}")
            y -= 8
            draw_line("Long-term prevention", size=12, gap=18)
            for item in PIR_PREVENTION:
                draw_wrapped(f"- {item['title']}: {item['desc']}")

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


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
        "benefits": BENEFITS,
    }


@app.get("/pir/download")
async def pir_download():
    content = build_pir_pdf()
    filename = f"pir-{PIR_INCIDENT['id'].lower()}-full-report.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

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
