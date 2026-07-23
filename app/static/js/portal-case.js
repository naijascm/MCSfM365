// Interactive escalation flow for the portal case page: modal + auto-refresh.
document.addEventListener("DOMContentLoaded", () => {
  const root = document.getElementById("case-root");
  if (!root) return;

  const stage = parseInt(root.dataset.stage || "0", 10);
  const maxStage = parseInt(root.dataset.maxStage || "4", 10);
  const impact = root.dataset.impact;
  const caseId = root.dataset.caseId;

  // ----- Escalation request modal open/close -----
  const modal = document.getElementById("escalation-modal");
  const openBtn = document.getElementById("open-escalation");
  const cancelBtn = document.getElementById("cancel-escalation");
  const closeBtn = document.getElementById("close-escalation");

  if (modal && openBtn) openBtn.addEventListener("click", () => modal.showModal());
  if (modal) {
    // Close the modal from the X or Cancel buttons.
    [cancelBtn, closeBtn].forEach((b) => {
      if (b) b.addEventListener("click", (e) => { e.preventDefault(); modal.close(); });
    });
    // Close when clicking the backdrop outside the dialog content.
    modal.addEventListener("click", (e) => { if (e.target === modal) modal.close(); });
  }

  // ----- Auto refresh: advance the escalation stage on a timer -----
  const toggle = document.getElementById("auto-refresh-toggle");
  if (!toggle) return;

  const STORAGE_KEY = "mcs-portal-auto-refresh";
  const REFRESH_MS = 3000;
  let timer = null;

  // Build the URL for the next escalation stage, preserving impact + escalation id.
  const nextUrl = () => {
    const p = new URLSearchParams();
    p.set("stage", String(stage + 1));
    if (impact) p.set("impact", impact);
    if (caseId) p.set("escalation", caseId);
    return `/portal/case?${p.toString()}`;
  };

  // Reflect the on/off state on the toggle button.
  const setPressed = (on) => {
    toggle.setAttribute("aria-pressed", on ? "true" : "false");
    toggle.innerHTML = `&#8635; Auto Refresh: ${on ? "On" : "Off"}`;
  };

  // Schedule the next stage advance when enabled and not yet resolved.
  const start = () => {
    if (stage >= maxStage) return;
    timer = window.setTimeout(() => { window.location.href = nextUrl(); }, REFRESH_MS);
  };

  // Cancel any pending stage advance.
  const stop = () => { if (timer) window.clearTimeout(timer); timer = null; };

  toggle.addEventListener("click", () => {
    const on = toggle.getAttribute("aria-pressed") !== "true";
    localStorage.setItem(STORAGE_KEY, on ? "1" : "0");
    setPressed(on);
    if (on) start(); else stop();
  });

  // Restore persisted state on load; reset once the case is resolved.
  if (stage >= maxStage) {
    localStorage.setItem(STORAGE_KEY, "0");
  } else if (localStorage.getItem(STORAGE_KEY) === "1") {
    setPressed(true);
    start();
  }
});
