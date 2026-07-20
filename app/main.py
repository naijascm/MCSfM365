from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI()

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"title": "MCS"},
    )


# Style guide page: a living demo of our shared design tokens.
@app.get("/styleguide", response_class=HTMLResponse)
async def styleguide(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="styleguide.html",
        context={"title": "MCS Style Guide"},
    )


# The four escalation lifecycle steps, in order.
_ESCALATION_STEPS = [
    ("Requested", "10:32 AM \u2022 Escalation submitted"),
    ("Routed to Engineering", "10:35 AM \u2022 Routed to the on-call team"),
    ("In Progress", "10:40 AM \u2022 Engineering is actively investigating"),
    ("Completed", "11:52 AM \u2022 Case resolution finalized"),
]

# Highest escalation stage; at this stage the case is resolved.
MAX_STAGE = 4


# Compute the stepper markers for the current escalation stage.
def _escalation_steps(stage: int):
    steps = []
    for index, (title, meta) in enumerate(_ESCALATION_STEPS, start=1):
        if stage >= MAX_STAGE or stage > index:
            state = "done"
        elif stage == index:
            state = "active"
        else:
            state = "pending"
        steps.append({"state": state, "title": title, "meta": meta})
    return steps


# Build the sample case for a given escalation stage (0 = not requested,
# 1-3 = escalation in progress, 4 = resolved).
def build_case(case_id: str, stage: int = 0, impact: str | None = None):
    stage = max(0, min(stage, MAX_STAGE))
    resolved = stage >= MAX_STAGE

    timeline = [
        {
            "state": "success",
            "title": "Case Created",
            "time": "Jun 14, 2024 10:00 AM",
            "description": "Case opened by support team automatically via monitoring alert.",
        },
        {
            "state": "active",
            "title": "Case Assigned",
            "time": "Jun 14, 2024 10:15 AM",
            "description": "Assigned to Alex Martinez (L3 Systems Engineer).",
        },
        {
            "state": "warning",
            "title": "No Updates Warning",
            "time": "Jun 15, 2024 10:00 PM",
            "description": "System generated: Case has not been updated in 24+ hours.",
        },
    ]

    if stage >= 1:
        impact_label = (impact or "critical").capitalize()
        timeline.append(
            {
                "state": "active",
                "title": "Escalation Requested",
                "time": "Jun 16, 2024 10:32 AM",
                "description": f"Escalation submitted to Engineering ({impact_label} impact).",
            }
        )
    if resolved:
        timeline.append(
            {
                "state": "success",
                "title": "Issue Resolved",
                "time": "Jun 16, 2024 11:52 AM",
                "description": "Exchange connectivity restored.",
            }
        )

    if stage >= 1:
        escalation = {"requested": True, "steps": _escalation_steps(stage)}
    else:
        escalation = {
            "requested": False,
            "state": "Not Requested",
            "detail": "No escalation request on record.",
        }

    return {
        "id": case_id,
        "title": "Exchange Outage",
        "severity": "SEV1",
        "status": "Resolved" if resolved else "In Progress",
        "resolved": resolved,
        "stage": stage,
        "max_stage": MAX_STAGE,
        "impact": impact,
        "priority": "Sev 1",
        "owner": "Alex Martinez",
        "description": (
            "Multiple users reporting inability to send or receive emails. "
            "Exchange server showing connectivity errors across APAC region. "
            "Internal team is investigating backend replication issues."
        ),
        "last_updated": "36 hrs ago",
        "sla_note": "This case exceeds the standard response interval for Sev 1 issues.",
        "created": "Jun 14, 2024",
        "affected_users": "2,400+",
        "viewer": {"name": "Jane Cooper", "role": "Customer Admin"},
        "escalation": escalation,
        "timeline": timeline,
        "quick_info": [
            {"key": "Product", "value": "Microsoft Exchange"},
            {"key": "Environment", "value": "Production"},
            {"key": "Region", "value": "APAC"},
            {"key": "Contract", "value": "Premier Support"},
        ],
    }


# Case detail page. The optional stage/impact query params drive the escalation
# lifecycle and let auto-refresh advance the case toward resolution.
@app.get("/cases/{case_id}", response_class=HTMLResponse)
async def case_detail(request: Request, case_id: str, stage: int = 0, impact: str | None = None):
    return templates.TemplateResponse(
        request=request,
        name="case_detail.html",
        context={"case": build_case(case_id, stage=stage, impact=impact)},
    )


# Submit a priority escalation, then redirect to the case at stage 1 (Requested).
@app.post("/cases/{case_id}/escalate")
async def escalate_case(
    case_id: str,
    impact: str = Form("critical"),
    reason: str = Form(""),
):
    return RedirectResponse(
        url=f"/cases/{case_id}?stage=1&impact={impact}",
        status_code=303,
    )
