import {
  appStore,
  getInspectionProgress,
  getRelevantSteps,
  navigateTab,
  recomputeTCOAndHeader,
  ui
} from "../store.js";
import { calculateTCOLocal, esc, formatINR, showToast } from "../utils.js";
import { saveCurrentInspection } from "./savedView.js";

export function buildReportSummaryText() {
  const { config, state } = appStore;
  const b = state.tco_breakdown || calculateTCOLocal(state.tco_input);
  const title = state.title || state.preset_id;
  const scanParts = (state.scan_result && state.scan_result.damaged_parts) || [];
  const stepIssues = getRelevantSteps().filter((s) => {
    const r = state.step_results[s.id];
    return r && (r.status === "minor" || r.status === "fail");
  });
  const verdict =
    b.verdict_code === "walk_away"
      ? (config.verdicts && config.verdicts.walk_away_title) || "DO NOT BUY"
      : b.verdict_code === "negotiate"
      ? (config.verdicts && config.verdicts.negotiate_title) || "NEGOTIATE"
      : (config.verdicts && config.verdicts.buy_title) || "GOOD TO BUY";

  const moUnit = ui("mo_unit", "mo");
  const kmUnit = ui("km_unit", "km");
  const lines = [
    `*${ui("app_name")}: ${title}*`,
    `Verdict: *${verdict}*`,
    `${ui("asking_label")}: ${formatINR(b.asking_price_inr)}`,
    `${ui("repairs_label")}: ${formatINR(b.immediate_repairs_inr)}`,
    `${ui("target_offer_label")}: *${formatINR(b.target_offer_inr)}*`,
    `${ui("net_tco_label")} (${state.tco_input.ownership_years} ${ui("yrs_unit", "yrs")}): ${formatINR(
      b.net_tco_inr
    )} (${formatINR(b.effective_monthly_inr)}/${moUnit} | ₹${b.cost_per_km_inr}/${kmUnit})`
  ];
  if (scanParts.length) {
    lines.push("Scan Issues:");
    scanParts.forEach((p) => lines.push(`- ${p.label} (${formatINR(p.estimated_repair_inr)}): ${p.issue}`));
  }
  if (stepIssues.length) {
    lines.push("Inspection Issues:");
    stepIssues.forEach((s) => {
      const r = state.step_results[s.id];
      lines.push(`- ${s.title} (${formatINR(r.repair_cost_inr)})`);
    });
  }
  return lines.join("\n");
}

async function copyWhatsAppSummary() {
  const text = buildReportSummaryText();
  try {
    await navigator.clipboard.writeText(text);
    showToast(ui("copied_toast"));
  } catch (_) {
    window.prompt("Copy summary:", text);
  }
}

function printFullReport() {
  const state = appStore.state;
  const b = state.tco_breakdown || calculateTCOLocal(state.tco_input);
  const pr = document.getElementById("print-report");
  const scanParts = (state.scan_result && state.scan_result.damaged_parts) || [];
  const stepsHtml = getRelevantSteps()
    .map((s) => {
      const r = state.step_results[s.id] || { status: "pending", repair_cost_inr: 0, note: "" };
      return `<tr>
        <td style="padding:5px;border:1px solid #cbd5e1">${esc(s.title)}</td>
        <td style="padding:5px;border:1px solid #cbd5e1">${esc(r.status)}</td>
        <td style="padding:5px;border:1px solid #cbd5e1">${formatINR(r.repair_cost_inr)}</td>
        <td style="padding:5px;border:1px solid #cbd5e1">${esc(r.note)}</td>
      </tr>`;
    })
    .join("");

  const moUnit = ui("mo_unit", "mo");
  const kmUnit = ui("km_unit", "km");
  pr.innerHTML = `
    <h1>${esc(ui("app_name"))} — ${esc(state.title || state.preset_id)}</h1>
    <p><strong>${esc(ui("asking_label"))}:</strong> ${formatINR(b.asking_price_inr)} |
       <strong>${esc(ui("repairs_label"))}:</strong> ${formatINR(b.immediate_repairs_inr)} |
       <strong>${esc(ui("target_offer_label"))}:</strong> ${formatINR(b.target_offer_inr)}</p>
    <p><strong>${esc(ui("net_tco_label"))}:</strong> ${formatINR(b.net_tco_inr)} (${formatINR(
    b.effective_monthly_inr
  )}/${esc(moUnit)} | ₹${b.cost_per_km_inr}/${esc(kmUnit)})</p>
    ${
      scanParts.length
        ? `<h3>${esc(ui("damaged_parts_title"))}</h3><ul>${scanParts
            .map((p) => `<li><strong>${esc(p.label)}</strong> (${formatINR(p.estimated_repair_inr)}): ${esc(p.issue)}</li>`)
            .join("")}</ul>`
        : ""
    }
    <h3>Checklist</h3>
    <table style="width:100%;border-collapse:collapse;font-size:12px">
      <thead><tr><th style="border:1px solid #cbd5e1;padding:5px">Step</th><th style="border:1px solid #cbd5e1;padding:5px">Status</th><th style="border:1px solid #cbd5e1;padding:5px">Repair</th><th style="border:1px solid #cbd5e1;padding:5px">Note</th></tr></thead>
      <tbody>${stepsHtml}</tbody>
    </table>
  `;
  window.print();
}

export function renderCostTab() {
  const container = document.getElementById("tab-cost");
  const { config, state } = appStore;
  const b = state.tco_breakdown || calculateTCOLocal(state.tco_input);
  const d = state.tco_input;
  const prog = getInspectionProgress();
  const vTexts = (config && config.verdicts) || {};
  const reasonMap = vTexts.reasons || {};
  const moUnit = ui("mo_unit", "mo");
  const kmUnit = ui("km_unit", "km");
  const mileageUnit =
    state.fuel_type === "ev"
      ? `${kmUnit}/kWh`
      : state.fuel_type === "cng"
      ? `${kmUnit}/kg`
      : `${kmUnit}/L`;

  let verdictHeroHtml = "";
  if (!prog.hasAnyEvaluation) {
    verdictHeroHtml = `
    <div class="verdict-hero v-pending">
      <h2 style="margin:0 0 6px;font-size:19px">🔍 ${esc(
        ui("pending_verdict_title", "NOT CHECKED YET")
      )}</h2>
      <p style="margin:0 0 10px;font-size:13.5px">${esc(ui("pending_verdict_sub"))}</p>
      <button type="button" class="btn btn-accent btn-sm" id="btn-start-checking">${esc(
        ui("pending_verdict_cta", "Start Scan or Checks")
      )} →</button>
    </div>`;
  } else {
    let vTitle = vTexts.buy_title || "GOOD TO BUY";
    let vSub = vTexts.buy_sub || "";
    if (b.verdict_code === "walk_away") {
      vTitle = vTexts.walk_away_title || "DO NOT BUY";
      vSub = vTexts.walk_away_sub || "";
    } else if (b.verdict_code === "negotiate") {
      vTitle = vTexts.negotiate_title || "NEGOTIATE";
      vSub = vTexts.negotiate_sub || "";
    }
    const translatedReasons = (b.verdict_reasons || []).map((r) => reasonMap[r] || r);
    verdictHeroHtml = `
    <div class="verdict-hero v-${esc(b.verdict_code)}">
      <h2 style="margin:0 0 6px;font-size:19px">${esc(vTitle)}</h2>
      <p style="margin:0 0 8px;font-size:13.5px">${esc(vSub)}</p>
      <ul style="margin:0;padding-left:18px;font-size:13px">
        ${translatedReasons.map((r) => `<li>${esc(r)}</li>`).join("")}
      </ul>
    </div>`;
  }

  const usingOfferPrice =
    d.negotiated_price_inr !== null && d.negotiated_price_inr !== undefined;

  const offerBannerHtml =
    b.verdict_code === "walk_away" && prog.hasAnyEvaluation
      ? `
    <div class="offer-box offer-walk">
      <div>
        <small style="color:#fecaca">${esc(ui("repairs_label"))}</small>
        <strong style="color:#fff">${formatINR(b.immediate_repairs_inr)}</strong>
      </div>
      <div style="text-align:right;max-width:62%">
        <span style="font-size:12.5px;font-weight:700;color:#fee2e2;line-height:1.3;display:block">${esc(
          ui("walk_away_offer_note")
        )}</span>
      </div>
    </div>`
      : `
    <div class="offer-box">
      <div>
        <small>${esc(ui("target_offer_label"))}</small>
        <strong>${formatINR(b.target_offer_inr)}</strong>
      </div>
      <div style="text-align:right">
        <small>${esc(ui("save_by_bargaining"))}</small>
        <span style="font-size:16px;font-weight:800;color:#fbbf24">${formatINR(
          b.suggested_discount_inr
        )}</span>
      </div>
    </div>`;

  const basisToggleHtml =
    b.suggested_discount_inr > 0 && b.verdict_code !== "walk_away"
      ? `
    <div class="basis-bar">
      <span style="font-size:12px;font-weight:700;color:var(--muted)">${esc(
        ui("calc_basis_label", "Calculate cost at:")
      )}</span>
      <div class="basis-pills">
        <button type="button" class="basis-btn ${!usingOfferPrice ? "active" : ""}" data-basis="asking">${esc(
          ui("calc_at_asking_btn", "Asking Price")
        )}</button>
        <button type="button" class="basis-btn ${usingOfferPrice ? "active" : ""}" data-basis="offer">${esc(
          ui("calc_at_offer_btn", "Target Offer")
        )}</button>
      </div>
    </div>`
      : "";

  const totalGross = Math.max(1, b.gross_spend_inr);
  const segs = [
    { k: ui("purchase_label", "Purchase"), val: b.effective_purchase_price_inr, color: "#0f172a" },
    { k: ui("repairs_label", "Repairs"), val: b.immediate_repairs_inr, color: "#ef4444" },
    {
      k: ui("rto_all_ins_label", "RTO + All Insurance & PUC"),
      val: b.rto_transfer_inr + b.first_year_insurance_inr + b.total_ongoing_insurance_puc_inr,
      color: "#6366f1"
    },
    { k: ui("fuel_label", "Fuel"), val: b.total_fuel_inr, color: "#f59e0b" },
    { k: ui("service_label", "Service"), val: b.total_maintenance_inr, color: "#10b981" }
  ];

  const barHtml = segs
    .map((s) => `<div style="width:${((s.val / totalGross) * 100).toFixed(1)}%;background:${s.color}"></div>`)
    .join("");
  const legendHtml = segs
    .map(
      (s) =>
        `<span><span class="dot" style="background:${s.color}"></span>${esc(s.k)}: ${formatINR(
          s.val
        )}</span>`
    )
    .join("");

  const projRows = (b.yearly_projection || [])
    .map(
      (yr) => `
    <tr>
      <td style="padding:6px 4px;border-bottom:1px solid #e2e8f0">${esc(ui("year_col", "Year"))} ${yr.year}</td>
      <td style="padding:6px 4px;border-bottom:1px solid #e2e8f0;text-align:right">${formatINR(
        yr.yearly_running_inr
      )}</td>
      <td style="padding:6px 4px;border-bottom:1px solid #e2e8f0;text-align:right">${formatINR(
        yr.resale_value_inr
      )}</td>
      <td style="padding:6px 4px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:700">${formatINR(
        yr.net_cost_if_sold_inr
      )}</td>
    </tr>`
    )
    .join("");

  const purchaseRowLabel = usingOfferPrice ? ui("target_offer_label") : ui("asking_label");

  container.innerHTML = `
    ${verdictHeroHtml}
    ${offerBannerHtml}

    <div class="tco-summary-grid">
      <div class="tco-kpi">
        <span>${esc(ui("upfront_total_label"))}</span>
        <strong>${formatINR(b.upfront_total_inr)}</strong>
      </div>
      <div class="tco-kpi">
        <span>${esc(ui("monthly_cost_label"))}</span>
        <strong>${formatINR(b.effective_monthly_inr)}/${esc(moUnit)}</strong>
        <small style="display:block;font-size:10px;color:var(--muted)">${esc(
          ui("after_resale_hint", "After resale")
        )}</small>
      </div>
      <div class="tco-kpi">
        <span>${esc(ui("per_km_label"))}</span>
        <strong>₹${b.cost_per_km_inr}/${esc(kmUnit)}</strong>
      </div>
    </div>

    <div class="card">
      <h3 class="card-title">${esc(ui("cost_title"))} (${d.ownership_years} ${esc(
    ui("yrs_unit", "yrs")
  )})</h3>
      ${basisToggleHtml}
      <div class="cost-bar">${barHtml}</div>
      <div class="cost-legend">${legendHtml}</div>
      <div style="margin-top:12px">
        <div class="row-line"><span>${esc(purchaseRowLabel)}</span><strong>${formatINR(
    b.effective_purchase_price_inr
  )}</strong></div>
        <div class="row-line"><span>${esc(ui("repairs_label"))}</span><strong>${formatINR(
    b.immediate_repairs_inr
  )}</strong></div>
        <div class="row-line"><span>${esc(ui("rto_ins_label", "RTO + 1st Yr Insurance"))}</span><strong>${formatINR(
          b.rto_transfer_inr + b.first_year_insurance_inr
        )}</strong></div>
        <div class="row-line"><span>${esc(ui("fuel_label"))} (${d.ownership_years} ${esc(
    ui("yrs_unit", "yrs")
  )})</span><strong>${formatINR(b.total_fuel_inr)}</strong></div>
        <div class="row-line"><span>${esc(
          ui("service_renewals_label", "Service, Renewals & PUC")
        )}</span><strong>${formatINR(
          b.total_maintenance_inr + b.total_ongoing_insurance_puc_inr
        )}</strong></div>
        <div class="row-line"><span>${esc(ui("resale_label"))}</span><strong style="color:var(--ok)">- ${formatINR(
    b.estimated_resale_inr
  )}</strong></div>
        <div class="row-line total"><span>${esc(ui("net_tco_label"))}</span><strong>${formatINR(
    b.net_tco_inr
  )}</strong></div>
      </div>
    </div>

    <div class="card">
      <h3 class="card-title">${esc(ui("adjust_usage_title", "Adjust Your Usage & Fees"))}</h3>
      <div class="grid-2">
        <div class="field">
          <label for="tco-years">${esc(ui("years_keep_label"))}</label>
          <select id="tco-years">
            ${[1, 2, 3, 4, 5, 6, 7]
              .map(
                (y) =>
                  `<option value="${y}" ${d.ownership_years === y ? "selected" : ""}>${y} ${esc(
                    ui("yrs_unit", "yrs")
                  )}</option>`
              )
              .join("")}
          </select>
        </div>
        <div class="field">
          <label for="tco-monthly-km">${esc(ui("monthly_km_label"))}</label>
          <input id="tco-monthly-km" type="number" inputmode="numeric" value="${esc(d.monthly_km)}" />
        </div>
        <div class="field" style="margin-bottom:0">
          <label for="tco-mileage">${esc(ui("mileage_base_label", "Real Mileage"))} (${esc(
    mileageUnit
  )})</label>
          <input id="tco-mileage" type="number" step="0.5" inputmode="decimal" value="${esc(
            d.mileage_km_per_unit
          )}" />
        </div>
        <div class="field" style="margin-bottom:0">
          <label for="tco-fuel-price">${esc(ui("fuel_price_label"))}</label>
          <input id="tco-fuel-price" type="number" step="0.5" inputmode="decimal" value="${esc(
            d.fuel_price_inr
          )}" />
        </div>
      </div>

      <details class="clean-details">
        <summary>${esc(ui("edit_fees_title", "Edit Service, RTO & Insurance Fees"))}</summary>
        <div class="clean-details-body">
          <div class="grid-2">
            <div class="field">
              <label for="tco-service">${esc(ui("annual_service_label"))}</label>
              <input id="tco-service" type="number" inputmode="numeric" value="${esc(
                d.annual_service_inr
              )}" />
            </div>
            <div class="field">
              <label for="tco-rto">${esc(ui("rto_label"))}</label>
              <input id="tco-rto" type="number" inputmode="numeric" value="${esc(
                d.rto_transfer_inr
              )}" />
            </div>
            <div class="field">
              <label for="tco-first-ins">${esc(ui("first_ins_label"))}</label>
              <input id="tco-first-ins" type="number" inputmode="numeric" value="${esc(
                d.first_year_insurance_inr
              )}" />
            </div>
            <div class="field">
              <label for="tco-ann-ins">${esc(ui("annual_ins_label"))}</label>
              <input id="tco-ann-ins" type="number" inputmode="numeric" value="${esc(
                d.annual_insurance_inr
              )}" />
            </div>
          </div>
          <div class="field" style="margin-bottom:0">
            <label for="tco-extra-buf">${esc(ui("extra_buffer_label", "Extra Repair Buffer (₹)"))}</label>
            <input id="tco-extra-buf" type="number" inputmode="numeric" value="${esc(
              d.extra_repair_buffer_inr
            )}" />
          </div>
        </div>
      </details>
    </div>

    <div class="card">
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead>
          <tr style="text-align:left;color:var(--muted)">
            <th style="padding:4px">${esc(ui("year_col", "Year"))}</th>
            <th style="padding:4px;text-align:right">${esc(ui("running_col", "Running"))}</th>
            <th style="padding:4px;text-align:right">${esc(ui("resale_col", "Resale"))}</th>
            <th style="padding:4px;text-align:right">${esc(ui("net_cost_col", "Net Cost"))}</th>
          </tr>
        </thead>
        <tbody>${projRows}</tbody>
      </table>
    </div>

    <div class="grid-2" style="margin-bottom:10px">
      <button type="button" class="btn btn-ok" id="btn-save-check">💾 ${esc(
        ui("save_check")
      )}</button>
      <button type="button" class="btn btn-accent" id="btn-copy-wa">💬 ${esc(
        ui("copy_whatsapp")
      )}</button>
    </div>
    <button type="button" class="btn btn-outline" id="btn-print-pdf">🖨️ ${esc(
      ui("print_pdf")
    )}</button>
  `;

  const startChkBtn = document.getElementById("btn-start-checking");
  if (startChkBtn) {
    startChkBtn.addEventListener("click", () => navigateTab("scan"));
  }

  container.querySelectorAll("[data-basis]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.basis === "offer") {
        state.tco_input.negotiated_price_inr = b.target_offer_inr;
      } else {
        state.tco_input.negotiated_price_inr = null;
      }
      recomputeTCOAndHeader();
      renderCostTab();
    });
  });

  const bindTcoField = (id, key, isFloat = false) => {
    const el = document.getElementById(id);
    el.addEventListener("change", () => {
      state.tco_input[key] = isFloat
        ? Math.max(0.5, Number(el.value) || 1)
        : Math.max(0, Number(el.value) || 0);
      recomputeTCOAndHeader();
      renderCostTab();
    });
  };
  bindTcoField("tco-years", "ownership_years");
  bindTcoField("tco-monthly-km", "monthly_km");
  bindTcoField("tco-mileage", "mileage_km_per_unit", true);
  bindTcoField("tco-fuel-price", "fuel_price_inr", true);
  bindTcoField("tco-service", "annual_service_inr");
  bindTcoField("tco-rto", "rto_transfer_inr");
  bindTcoField("tco-first-ins", "first_year_insurance_inr");
  bindTcoField("tco-ann-ins", "annual_insurance_inr");
  bindTcoField("tco-extra-buf", "extra_repair_buffer_inr");

  document.getElementById("btn-save-check").addEventListener("click", () => saveCurrentInspection(false));
  document.getElementById("btn-copy-wa").addEventListener("click", copyWhatsAppSummary);
  document.getElementById("btn-print-pdf").addEventListener("click", printFullReport);
}
