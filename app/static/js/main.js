import {
  appStore,
  defaultSession,
  getInspectionProgress,
  loadConfig,
  loadLocalSession,
  recomputeTCOAndHeader,
  registerViewHooks,
  relocalizeScanInState,
  ui
} from "./store.js";
import { calculateTCOLocal, esc, formatINR } from "./utils.js";
import { renderCostTab } from "./views/costView.js";
import { renderSavedTab } from "./views/savedView.js";
import { renderScanTab } from "./views/scanView.js";
import { renderStepsTab } from "./views/stepsView.js";

function renderHeaderAndDealBar() {
  const { config, state } = appStore;
  document.getElementById("hdr-app-name").textContent = ui("app_name", "GaadiCheck");
  document.getElementById("hdr-app-tagline").textContent = ui("app_tagline");
  document.getElementById("nav-label-scan").textContent = ui("nav_scan");
  document.getElementById("nav-label-steps").textContent = ui("nav_steps");
  document.getElementById("nav-label-cost").textContent = ui("nav_cost");
  document.getElementById("nav-label-saved").textContent = ui("nav_saved");

  const langSelect = document.getElementById("lang-select");
  if (config && config.available_languages) {
    langSelect.innerHTML = config.available_languages
      .map(
        (l) =>
          `<option value="${esc(l.code)}" ${l.code === state.language ? "selected" : ""}>${esc(
            l.native_name
          )}</option>`
      )
      .join("");
  }

  const b = state.tco_breakdown || calculateTCOLocal(state.tco_input);
  document.getElementById("bar-offer-label").textContent = ui("target_offer_label");
  document.getElementById("bar-offer-value").textContent = formatINR(b.target_offer_inr);
  document.getElementById("bar-repairs-label").textContent = ui("repairs_label");
  document.getElementById("bar-repairs-value").textContent = formatINR(b.immediate_repairs_inr);

  const pill = document.getElementById("bar-verdict-pill");
  const verdicts = (config && config.verdicts) || {};
  const prog = getInspectionProgress();
  pill.className = "verdict-pill";
  if (!prog.hasAnyEvaluation) {
    pill.classList.add("pill-pending");
    pill.textContent = ui("pending_verdict_title", "NOT CHECKED YET");
  } else if (b.verdict_code === "walk_away") {
    pill.classList.add("pill-walk");
    pill.textContent = verdicts.walk_away_title || "DO NOT BUY";
  } else if (b.verdict_code === "negotiate") {
    pill.classList.add("pill-negotiate");
    pill.textContent = verdicts.negotiate_title || "NEGOTIATE";
  } else {
    pill.classList.add("pill-buy");
    pill.textContent = verdicts.buy_title || "GOOD TO BUY";
  }

  const badge = document.getElementById("nav-steps-badge");
  if (prog.issueCount > 0) {
    badge.textContent = String(prog.issueCount);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
}

function renderAll() {
  renderHeaderAndDealBar();
  renderScanTab();
  renderStepsTab();
  renderCostTab();
  renderSavedTab();
}

function switchTab(tab) {
  appStore.activeTab = tab;
  document.querySelectorAll(".tab-panel").forEach((el) => el.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach((el) => el.classList.remove("active"));
  const panel = document.getElementById("tab-" + tab);
  if (panel) panel.classList.add("active");
  const navBtn = document.querySelector(`.nav-btn[data-tab="${tab}"]`);
  if (navBtn) navBtn.classList.add("active");
  if (tab === "steps") renderStepsTab();
  if (tab === "cost") renderCostTab();
  if (tab === "saved") renderSavedTab();
  window.scrollTo(0, 0);
}

registerViewHooks({
  renderAll,
  renderHeaderAndDealBar,
  switchTab
});

async function init() {
  const saved = loadLocalSession();
  appStore.state = saved || defaultSession("en");
  await loadConfig(appStore.state.language || "en");
  relocalizeScanInState();
  recomputeTCOAndHeader();
  renderAll();

  document.getElementById("lang-select").addEventListener("change", async (e) => {
    appStore.state.language = e.target.value;
    await loadConfig(appStore.state.language);
    relocalizeScanInState();
    recomputeTCOAndHeader();
    renderAll();
  });

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.getElementById("live-deal-bar").addEventListener("click", () => switchTab("cost"));
  window.addEventListener("online", () => {
    if (appStore.activeTab === "saved") renderSavedTab();
  });
  window.addEventListener("offline", () => {
    if (appStore.activeTab === "saved") renderSavedTab();
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

document.addEventListener("DOMContentLoaded", init);
