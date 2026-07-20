// Case detail page interactivity: open/close the escalation modal.
document.addEventListener("DOMContentLoaded", () => {
  const modal = document.getElementById("escalation-modal");
  const openBtn = document.getElementById("open-escalation");
  const cancelBtn = document.getElementById("cancel-escalation");
  const closeBtn = document.getElementById("close-escalation");

  if (!modal) return;

  // Open the modal when the escalation button is clicked.
  if (openBtn) openBtn.addEventListener("click", () => modal.showModal());

  // Close the modal from the X or Cancel buttons.
  [cancelBtn, closeBtn].forEach((btn) => {
    if (btn) btn.addEventListener("click", () => modal.close());
  });

  // Close when clicking the backdrop outside the dialog content.
  modal.addEventListener("click", (event) => {
    if (event.target === modal) modal.close();
  });
});

// Auto Refresh: advances the escalation stage on a timer so the user can watch
// the flow progress (Requested -> Routed -> In Progress -> Resolved) hands-free.
document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.getElementById("auto-refresh-toggle");
  if (!toggle) return;

  const body = document.body;
  const stage = parseInt(body.dataset.stage || "0", 10);
  const maxStage = parseInt(body.dataset.maxStage || "4", 10);
  const caseId = body.dataset.caseId;
  const impact = body.dataset.impact;
  const STORAGE_KEY = "mcs-auto-refresh";
  const REFRESH_MS = 3000;

  // Reflect the persisted on/off state on the toggle button.
  const setPressed = (on) => {
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.innerHTML = `&#8635; Auto Refresh: ${on ? "On" : "Off"}`;
  };

  // Build the URL for the next escalation stage, preserving the impact param.
  const nextStageUrl = () => {
    const params = new URLSearchParams();
    params.set("stage", String(stage + 1));
    if (impact) params.set("impact", impact);
    return `/cases/${caseId}?${params.toString()}`;
  };

  let timer = null;

  // Start polling toward the next stage when enabled and not yet resolved.
  const start = () => {
    if (stage >= maxStage) return;
    timer = window.setTimeout(() => {
      window.location.href = nextStageUrl();
    }, REFRESH_MS);
  };

  // Cancel any pending stage advance.
  const stop = () => {
    if (timer) window.clearTimeout(timer);
    timer = null;
  };

  // Persist the toggle and start/stop the timer accordingly.
  const applyState = (on) => {
    localStorage.setItem(STORAGE_KEY, on ? "1" : "0");
    setPressed(on);
    if (on) start();
    else stop();
  };

  toggle.addEventListener("click", () => {
    const on = toggle.getAttribute("aria-pressed") !== "true";
    applyState(on);
  });

  // Restore persisted state on load; if resolved, reset the toggle to off.
  const enabled = localStorage.getItem(STORAGE_KEY) === "1";
  if (stage >= maxStage) {
    localStorage.setItem(STORAGE_KEY, "0");
    setPressed(false);
  } else {
    setPressed(enabled);
    if (enabled) start();
  }
});
