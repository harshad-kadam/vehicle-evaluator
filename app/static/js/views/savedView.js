import {
  deleteServerInspection,
  listServerInspections,
  saveServerInspection
} from "../api.js";
import { SAVED_KEY } from "../constants.js";
import {
  appStore,
  navigateTab,
  recomputeTCOAndHeader,
  relocalizeScanInState,
  requestRenderAll,
  startFreshCheck,
  ui
} from "../store.js";
import { esc, formatINR, showToast } from "../utils.js";

export async function saveCurrentInspection(goToSaved) {
  recomputeTCOAndHeader();
  const { config, state } = appStore;
  const record = {
    ...state,
    title:
      (state.title || "").trim() ||
      ((config.presets || []).find((p) => p.id === state.preset_id) || {}).label ||
      "Used Vehicle Check",
    updated_at: new Date().toISOString()
  };

  try {
    const list = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]");
    const filtered = list.filter((item) => item.id !== record.id);
    filtered.unshift(record);
    localStorage.setItem(SAVED_KEY, JSON.stringify(filtered.slice(0, 30)));
  } catch (_) {}

  try {
    await saveServerInspection(record);
  } catch (_) {}

  showToast(ui("saved_toast"));
  if (goToSaved) navigateTab("saved");
  else renderSavedTab();
}

export async function renderSavedTab() {
  const container = document.getElementById("tab-saved");
  const { config, state } = appStore;
  let items = [];
  try {
    items = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]");
  } catch (_) {}

  try {
    const serverItems = await listServerInspections();
    const byId = new Map();
    serverItems.forEach((x) => byId.set(x.id, x));
    items.forEach((x) => {
      if (!byId.has(x.id)) byId.set(x.id, x);
    });
    items = Array.from(byId.values()).sort((a, b) =>
      String(b.updated_at || "").localeCompare(String(a.updated_at || ""))
    );
  } catch (_) {}

  const isOnline = typeof navigator === "undefined" || navigator.onLine !== false;
  const statusBadge = `<span class="status-chip ${isOnline ? "" : "offline"}">● ${esc(
    ui("offline_ready_badge", "Offline-Ready")
  )}</span>`;

  const listHtml = items.length
    ? items
        .map((item) => {
          const b = item.tco_breakdown || {};
          const ti = item.tco_input || {};
          const hasEval =
            Boolean(item.scan_result && item.scan_result.vehicle_detected !== false) ||
            Object.values(item.step_results || {}).some((r) => r && r.status !== "pending");
          const vCode = b.verdict_code || "negotiate";
          const pillCls = !hasEval
            ? "pill-pending"
            : vCode === "walk_away"
            ? "pill-walk"
            : vCode === "buy"
            ? "pill-buy"
            : "pill-negotiate";
          const vLabel = !hasEval
            ? ui("pending_verdict_title", "NOT CHECKED YET")
            : vCode === "walk_away"
            ? (config.verdicts && config.verdicts.walk_away_title) || "DO NOT BUY"
            : vCode === "buy"
            ? (config.verdicts && config.verdicts.buy_title) || "GOOD TO BUY"
            : (config.verdicts && config.verdicts.negotiate_title) || "NEGOTIATE";

          const checkedCnt = Object.values(item.step_results || {}).filter(
            (r) => r && r.status !== "pending"
          ).length;
          const odoText = ti.odometer_km
            ? `${Number(ti.odometer_km).toLocaleString("en-IN")} ${ui("km_unit", "km")}`
            : "";
          const dateText = item.updated_at
            ? new Date(item.updated_at).toLocaleDateString(undefined, {
                day: "numeric",
                month: "short"
              })
            : "";
          const metaBits = [
            ui(item.fuel_type || "petrol"),
            odoText,
            checkedCnt ? `${checkedCnt} ${ui("checked_progress_label", "Checked")}` : "",
            dateText
          ].filter(Boolean);

          return `
          <div class="card">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
              <div>
                <strong>${item.id === state.id ? "● " : ""}${esc(item.title || "Used Vehicle")}</strong>
                <div class="muted" style="margin:2px 0">
                  ${formatINR(ti.asking_price_inr || 0)} • ${esc(
            ui("target_offer_label")
          )}: ${formatINR(b.target_offer_inr || 0)}
                </div>
                ${
                  metaBits.length
                    ? `<div class="muted" style="margin:2px 0;font-size:11.5px">${esc(
                        metaBits.join(" • ")
                      )}</div>`
                    : ""
                }
              </div>
              <span class="verdict-pill ${pillCls}">${esc(vLabel)}</span>
            </div>
            <div class="grid-2" style="margin-top:8px">
              <button type="button" class="btn btn-outline btn-sm" data-load-id="${esc(item.id)}">${esc(
            ui("open_btn", "Open")
          )}</button>
              <button type="button" class="btn btn-outline btn-sm" data-del-id="${esc(
                item.id
              )}" style="color:var(--danger)">${esc(ui("delete_btn", "Delete"))}</button>
            </div>
          </div>`;
        })
        .join("")
    : `<div class="card"><p class="muted">${esc(ui("no_saved"))}</p></div>`;

  container.innerHTML = `
    <div class="card">
      <div class="card-head-row">
        <h2 class="card-title">${esc(ui("saved_title"))}</h2>
        ${statusBadge}
      </div>
      <button type="button" class="btn btn-primary" id="btn-new-check">+ ${esc(
        ui("new_check")
      )}</button>
    </div>
    ${listHtml}
  `;

  document.getElementById("btn-new-check").addEventListener("click", () => {
    startFreshCheck(false);
    navigateTab("scan");
  });

  container.querySelectorAll("[data-load-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const found = items.find((x) => x.id === btn.dataset.loadId);
      if (found) {
        appStore.state = found;
        relocalizeScanInState();
        recomputeTCOAndHeader();
        requestRenderAll();
        showToast(ui("loaded_toast", "Loaded saved check."));
        navigateTab("cost");
      }
    });
  });

  container.querySelectorAll("[data-del-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.delId;
      try {
        const list = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]").filter((x) => x.id !== id);
        localStorage.setItem(SAVED_KEY, JSON.stringify(list));
      } catch (_) {}
      try {
        await deleteServerInspection(id);
      } catch (_) {}
      renderSavedTab();
    });
  });
}
