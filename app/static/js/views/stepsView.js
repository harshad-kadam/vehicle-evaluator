import {
  appStore,
  getRelevantSteps,
  navigateTab,
  persistLocal,
  recomputeTCOAndHeader,
  ui
} from "../store.js";
import { esc, formatINR, showToast } from "../utils.js";

export function renderStepsTab() {
  const container = document.getElementById("tab-steps");
  const { config, state } = appStore;
  const phases = (config && config.phases) || [];
  const relevantSteps = getRelevantSteps();
  const wizardPhases = phases.filter((p) => !p.is_scan_phase);

  if (!wizardPhases.some((p) => p.id === state.current_phase)) {
    state.current_phase = wizardPhases[0] ? wizardPhases[0].id : "walkaround";
  }

  const phaseSteps = relevantSteps.filter((s) => s.phase_id === state.current_phase);
  if (!phaseSteps.some((s) => s.id === appStore.activeStepId)) {
    appStore.activeStepId = phaseSteps[0] ? phaseSteps[0].id : null;
  }

  const currentStep = phaseSteps.find((s) => s.id === appStore.activeStepId) || phaseSteps[0];
  const stepIndex = phaseSteps.findIndex((s) => currentStep && s.id === currentStep.id);

  const completedAll = relevantSteps.filter(
    (s) => state.step_results[s.id] && state.step_results[s.id].status !== "pending"
  ).length;
  const pct = relevantSteps.length ? Math.round((completedAll / relevantSteps.length) * 100) : 0;

  const scanDone = Boolean(state.scan_result && state.scan_result.vehicle_detected !== false);
  const phasePills = [
    `<button type="button" class="phase-pill ${scanDone ? "done" : ""}" id="pill-back-scan">1. ${esc(
      (phases.find((p) => p.is_scan_phase) || {}).title || "Video Scan"
    )} ${scanDone ? "✓" : ""}</button>`
  ]
    .concat(
      wizardPhases.map((p) => {
        const pSteps = relevantSteps.filter((s) => s.phase_id === p.id);
        const pDone =
          pSteps.length > 0 &&
          pSteps.every((s) => state.step_results[s.id] && state.step_results[s.id].status !== "pending");
        const pillTitle =
          state.vehicle_type === "two_wheeler" && p.id === "controls"
            ? ui("phase_controls_2w_title", p.title)
            : p.title;
        return `<button type="button" class="phase-pill ${
          state.current_phase === p.id ? "active" : ""
        } ${pDone ? "done" : ""}" data-phase="${esc(p.id)}">${p.order}. ${esc(pillTitle)}${
          pDone ? " ✓" : ""
        }</button>`;
      })
    )
    .join("");

  const activePhaseObj = wizardPhases.find((p) => p.id === state.current_phase) || {};
  const isControls2W = state.vehicle_type === "two_wheeler" && activePhaseObj.id === "controls";
  const activePhaseTitle = isControls2W
    ? ui("phase_controls_2w_title", activePhaseObj.title)
    : activePhaseObj.title;
  const activePhaseDesc = isControls2W
    ? ui("phase_controls_2w_desc", activePhaseObj.desc)
    : activePhaseObj.desc;
  const activePhaseIdx = wizardPhases.findIndex((p) => p.id === state.current_phase);
  const isVeryLastStep =
    activePhaseIdx === wizardPhases.length - 1 && stepIndex === phaseSteps.length - 1;
  const hasPendingInPhase = phaseSteps.some(
    (s) => !state.step_results[s.id] || state.step_results[s.id].status === "pending"
  );

  let extraPhaseNotice = "";
  if (activePhaseObj.is_end_paperwork) {
    if (state.tco_input.has_major_dealbreaker) {
      extraPhaseNotice = `<div class="alert-banner alert-danger"><strong>⚠️ ${esc(
        ui("paperwork_warning_if_bad")
      )}</strong></div>`;
    } else {
      extraPhaseNotice = `<div class="alert-banner alert-ok"><strong>📄 ${esc(
        ui("paperwork_end_notice")
      )}</strong></div>`;
    }
  }

  const stepRecord = (currentStep && state.step_results[currentStep.id]) || {
    step_id: currentStep ? currentStep.id : "",
    phase_id: state.current_phase,
    status: "pending",
    repair_cost_inr: 0,
    note: ""
  };

  const defaultRepair = currentStep
    ? state.vehicle_type === "two_wheeler"
      ? currentStep.default_repair_2w
      : currentStep.default_repair_4w
    : 0;
  const failRepair = Math.round(defaultRepair * 1.4);

  const stepDots = phaseSteps
    .map((s, i) => {
      const st = (state.step_results[s.id] && state.step_results[s.id].status) || "pending";
      const badge =
        st === "pass"
          ? "✅ "
          : st === "minor"
          ? "⚠️ "
          : st === "fail"
          ? "🛑 "
          : st === "skip"
          ? "⏭️ "
          : `${i + 1}. `;
      return `<button type="button" class="part-chip ${
        currentStep && s.id === currentStep.id ? "tagged" : ""
      }" data-step-jump="${esc(s.id)}">${badge}${esc(s.title)}</button>`;
    })
    .join("");

  const transferGuideHtml = activePhaseObj.is_end_paperwork
    ? `
    <div class="card">
      <h3 class="card-title">🪪 ${esc(ui("transfer_guide_title"))}</h3>
      <ul class="transfer-list">
        ${(config.ui.transfer_steps || []).map((line) => `<li>${esc(line)}</li>`).join("")}
      </ul>
    </div>`
    : "";

  container.innerHTML = `
    <div class="phase-strip">${phasePills}</div>
    <div class="step-progress-row">
      <div class="step-progress"><div class="step-progress-fill" style="width:${pct}%"></div></div>
      <span class="step-progress-label">${esc(
        ui("checked_progress_label", "Checked")
      )}: ${completedAll}/${relevantSteps.length}</span>
    </div>
    ${extraPhaseNotice}

    ${
      currentStep
        ? `
      <div class="card">
        <div class="card-head-row" style="margin-bottom:6px">
          <div class="muted" style="margin:0;font-weight:700">${esc(
            activePhaseTitle
          )} • ${stepIndex + 1}/${phaseSteps.length}</div>
          ${
            hasPendingInPhase
              ? `<button type="button" class="mini-link-btn" id="btn-mark-phase-good">✅ ${esc(
                  ui("mark_rest_good_btn", "Mark Remaining Good")
                )}</button>`
              : ""
          }
        </div>
        <h2 class="card-title">${esc(currentStep.title)}</h2>
        <p class="muted">${esc(activePhaseDesc)}</p>

        <div class="guide-box guide-action">
          <span class="guide-label">👉 ${esc(ui("step_action_label"))}</span>
          ${esc(currentStep.action)}
        </div>
        <div class="guide-box guide-good">
          <span class="guide-label">✅ ${esc(ui("step_good_label"))}</span>
          ${esc(currentStep.good)}
        </div>
        <div class="guide-box guide-red">
          <span class="guide-label">🚩 ${esc(ui("step_red_label"))}</span>
          ${esc(currentStep.red_flag)}
        </div>

        <div class="status-grid">
          <button type="button" class="status-btn s-pass ${
            stepRecord.status === "pass" ? "selected" : ""
          }" data-status="pass"><span>✅ ${esc(ui("btn_pass"))}</span></button>
          <button type="button" class="status-btn s-minor ${
            stepRecord.status === "minor" ? "selected" : ""
          }" data-status="minor">
            <span>⚠️ ${esc(ui("btn_minor"))}</span>
            ${defaultRepair > 0 ? `<small>+${formatINR(defaultRepair)}</small>` : ""}
          </button>
          <button type="button" class="status-btn s-fail ${
            stepRecord.status === "fail" ? "selected" : ""
          }" data-status="fail">
            <span>🛑 ${esc(ui("btn_fail"))}</span>
            ${failRepair > 0 ? `<small>+${formatINR(failRepair)}</small>` : ""}
          </button>
          <button type="button" class="status-btn s-skip ${
            stepRecord.status === "skip" ? "selected" : ""
          }" data-status="skip"><span>⏭️ ${esc(ui("btn_skip"))}</span></button>
        </div>

        ${
          stepRecord.status === "minor" || stepRecord.status === "fail"
            ? `
          <div class="field">
            <label for="inp-step-repair">${esc(ui("repair_est_label"))}</label>
            <input id="inp-step-repair" type="number" inputmode="numeric" value="${esc(
              stepRecord.repair_cost_inr
            )}" />
          </div>`
            : ""
        }

        <div class="field" style="margin-bottom:4px">
          <label for="inp-step-note">${esc(ui("note_label"))}</label>
          <input id="inp-step-note" type="text" value="${esc(
            stepRecord.note
          )}" placeholder="${esc(ui("optional_note_ph", "Optional note..."))}" />
        </div>

        <div class="step-nav-row">
          <button type="button" class="btn btn-outline" id="btn-prev-step">${esc(
            ui("prev_step")
          )}</button>
          <button type="button" class="btn btn-primary" id="btn-next-step">${esc(
            isVeryLastStep ? ui("finish_to_cost_btn", "See Final Cost & Deal") : ui("next_step")
          )} →</button>
        </div>
      </div>`
        : ""
    }

    <div class="card">
      <div class="part-chips">${stepDots}</div>
    </div>

    ${transferGuideHtml}
  `;

  const actPill = container.querySelector(".phase-pill.active");
  if (actPill && typeof actPill.scrollIntoView === "function") {
    actPill.scrollIntoView({ behavior: "auto", inline: "center", block: "nearest" });
  }

  const markRestBtn = document.getElementById("btn-mark-phase-good");
  if (markRestBtn) {
    markRestBtn.addEventListener("click", () => {
      phaseSteps.forEach((s) => {
        const cur = state.step_results[s.id];
        if (!cur || cur.status === "pending") {
          state.step_results[s.id] = {
            step_id: s.id,
            phase_id: s.phase_id,
            status: "pass",
            repair_cost_inr: 0,
            note: (cur && cur.note) || ""
          };
        }
      });
      recomputeTCOAndHeader();
      showToast(ui("mark_rest_toast", "Remaining checks in this phase marked Good."));
      renderStepsTab();
    });
  }

  const backScan = document.getElementById("pill-back-scan");
  if (backScan) backScan.addEventListener("click", () => navigateTab("scan"));

  container.querySelectorAll("[data-phase]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.current_phase = btn.dataset.phase;
      appStore.activeStepId = null;
      persistLocal();
      renderStepsTab();
    });
  });

  container.querySelectorAll("[data-step-jump]").forEach((btn) => {
    btn.addEventListener("click", () => {
      appStore.activeStepId = btn.dataset.stepJump;
      renderStepsTab();
    });
  });

  container.querySelectorAll("[data-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!currentStep) return;
      const st = btn.dataset.status;
      const existing = state.step_results[currentStep.id] || {};
      let cost = Number(existing.repair_cost_inr) || 0;
      if (st === "pass" || st === "skip") {
        cost = 0;
      } else if (cost === 0) {
        cost = st === "fail" ? Math.round(defaultRepair * 1.4) : defaultRepair;
      }
      state.step_results[currentStep.id] = {
        step_id: currentStep.id,
        phase_id: currentStep.phase_id,
        status: st,
        repair_cost_inr: cost,
        note: existing.note || ""
      };
      recomputeTCOAndHeader();
      renderStepsTab();
    });
  });

  const repairInp = document.getElementById("inp-step-repair");
  if (repairInp && currentStep) {
    repairInp.addEventListener("change", () => {
      state.step_results[currentStep.id].repair_cost_inr = Math.max(0, Number(repairInp.value) || 0);
      recomputeTCOAndHeader();
    });
  }

  const noteInp = document.getElementById("inp-step-note");
  if (noteInp && currentStep) {
    noteInp.addEventListener("input", () => {
      const existing = state.step_results[currentStep.id] || {
        step_id: currentStep.id,
        phase_id: currentStep.phase_id,
        status: "pending",
        repair_cost_inr: 0,
        note: ""
      };
      existing.note = noteInp.value;
      state.step_results[currentStep.id] = existing;
      persistLocal();
    });
  }

  const prevBtn = document.getElementById("btn-prev-step");
  const nextBtn = document.getElementById("btn-next-step");
  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      if (stepIndex > 0) {
        appStore.activeStepId = phaseSteps[stepIndex - 1].id;
        renderStepsTab();
      } else {
        const pIdx = wizardPhases.findIndex((p) => p.id === state.current_phase);
        if (pIdx > 0) {
          state.current_phase = wizardPhases[pIdx - 1].id;
          const prevPhaseSteps = relevantSteps.filter((s) => s.phase_id === state.current_phase);
          appStore.activeStepId = prevPhaseSteps.length
            ? prevPhaseSteps[prevPhaseSteps.length - 1].id
            : null;
          renderStepsTab();
        } else {
          navigateTab("scan");
        }
      }
    });
  }

  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      if (stepIndex < phaseSteps.length - 1) {
        appStore.activeStepId = phaseSteps[stepIndex + 1].id;
        renderStepsTab();
      } else {
        const pIdx = wizardPhases.findIndex((p) => p.id === state.current_phase);
        if (pIdx < wizardPhases.length - 1) {
          state.current_phase = wizardPhases[pIdx + 1].id;
          appStore.activeStepId = null;
          renderStepsTab();
        } else {
          navigateTab("cost");
        }
      }
    });
  }
}
