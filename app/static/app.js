(() => {
  "use strict";

  const STORAGE_KEY = "gaadicheck_active_v1";
  const SAVED_KEY = "gaadicheck_saved_v1";
  const LOCALE_CACHE_PREFIX = "gaadicheck_locale_v5_";

  const MANUAL_PARTS = {
    two_wheeler: [
      { part: "front_tire", label: "Front / Rear Tire", severity: "minor", repair: 2600, issue: "Low tread or cracked tire rubber" },
      { part: "front_fork", label: "Front Fork Seal", severity: "minor", repair: 1500, issue: "Oil ring or leaky fork seal" },
      { part: "body_panel", label: "Side Panel / Fairing", severity: "minor", repair: 2200, issue: "Scratched or cracked body panel" },
      { part: "chain_sprocket", label: "Chain & Sprocket", severity: "minor", repair: 1800, issue: "Loose noisy chain or worn teeth" },
      { part: "headlight", label: "Headlight / Tail Lamp", severity: "minor", repair: 1600, issue: "Cracked lens or moisture inside" },
      { part: "chassis_bend", label: "Frame / Heavy Rust", severity: "major", repair: 14000, issue: "Bent frame or deep chassis rust (major safety risk)" }
    ],
    four_wheeler: [
      { part: "tires_set", label: "Worn Tires", severity: "minor", repair: 14000, issue: "Bald tread or old cracked tires" },
      { part: "bumper_dent", label: "Bumper / Door Dent", severity: "minor", repair: 6500, issue: "Visible dent or deep bumper scrape" },
      { part: "windshield_light", label: "Glass / Headlight", severity: "minor", repair: 7500, issue: "Cracked windshield chip or hazy headlight" },
      { part: "oil_leak", label: "Under-Engine Leak", severity: "major", repair: 22000, issue: "Active oil or coolant leak below engine" },
      { part: "heavy_rust", label: "Floor / Sill Rust", severity: "major", repair: 35000, issue: "Deep rust under floor mats or sills (flood clue)" },
      { part: "exhaust_smoke", label: "Heavy Smoke", severity: "major", repair: 55000, issue: "Thick white or blue smoke from exhaust" }
    ]
  };

  let config = null;
  let state = null;
  let pendingMedia = {
    videoFile: null,
    imageFiles: [],
    photoPreviews: [],
    audioMetrics: null,
    plateHint: "",
    userNotes: ""
  };
  let activeTab = "scan";
  let activeStepId = null;

  function uid() {
    return "chk_" + Math.random().toString(36).slice(2, 10);
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatINR(num) {
    const n = Math.round(Number(num) || 0);
    return "₹" + n.toLocaleString("en-IN");
  }

  function ui(key, fallback) {
    return (config && config.ui && config.ui[key]) || fallback || key;
  }

  function defaultSession(lang = "en") {
    return {
      id: uid(),
      title: "",
      language: lang,
      vehicle_type: "four_wheeler",
      fuel_type: "petrol",
      preset_id: "hatchback_petrol",
      scan_result: null,
      step_results: {},
      tco_input: {
        vehicle_type: "four_wheeler",
        fuel_type: "petrol",
        preset_id: "hatchback_petrol",
        vehicle_name: "",
        asking_price_inr: 420000,
        negotiated_price_inr: null,
        vehicle_age_years: 4,
        odometer_km: 38000,
        ownership_years: 3,
        monthly_km: 800,
        mileage_km_per_unit: 16.0,
        fuel_price_inr: 104.0,
        annual_service_inr: 7500,
        annual_insurance_inr: 9800,
        first_year_insurance_inr: 11500,
        rto_transfer_inr: 4000,
        scan_repair_inr: 0,
        checklist_repair_inr: 0,
        extra_repair_buffer_inr: 0,
        has_major_dealbreaker: false,
        dealbreaker_reasons: [],
        language: lang
      },
      tco_breakdown: null,
      current_phase: "walkaround"
    };
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  function persistLocal() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (_) {}
  }

  function loadLocalSession() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) return JSON.parse(raw);
    } catch (_) {}
    return null;
  }

  async function loadConfig(lang) {
    try {
      const res = await fetch(`/api/config?lang=${encodeURIComponent(lang)}`, { cache: "no-store" });
      if (res.ok) {
        config = await res.json();
        try {
          localStorage.setItem(LOCALE_CACHE_PREFIX + lang, JSON.stringify(config));
        } catch (_) {}
        return;
      }
    } catch (_) {}
    try {
      const cached = localStorage.getItem(LOCALE_CACHE_PREFIX + lang);
      if (cached) {
        config = JSON.parse(cached);
        return;
      }
    } catch (_) {}
  }

  function getRelevantSteps() {
    if (!config || !config.steps) return [];
    return config.steps.filter(
      (s) =>
        s.vehicle_types.includes(state.vehicle_type) &&
        s.fuel_types.includes(state.fuel_type)
    );
  }

  function syncRepairTotalsAndDealbreakers() {
    const scanParts = (state.scan_result && state.scan_result.damaged_parts) || [];
    const scanRepair = scanParts.reduce((acc, p) => acc + (Number(p.estimated_repair_inr) || 0), 0);
    if (state.scan_result) {
      state.scan_result.total_scan_repair_inr = scanRepair;
      const hasMajorScan = scanParts.some((p) => p.severity === "major");
      state.scan_result.has_major_problem = hasMajorScan;
      state.scan_result.do_not_buy_alert = hasMajorScan;
    }

    const relevant = getRelevantSteps();
    const relevantMap = Object.fromEntries(relevant.map((s) => [s.id, s]));
    let checklistRepair = 0;
    const dealbreakers = [];

    if (state.scan_result && state.scan_result.has_major_problem) {
      const reasons = state.scan_result.do_not_buy_reasons || [];
      if (reasons.length) {
        dealbreakers.push(...reasons);
      } else {
        dealbreakers.push("Major issue detected in vehicle video scan.");
      }
    }

    for (const [stepId, rec] of Object.entries(state.step_results || {})) {
      const def = relevantMap[stepId];
      if (!def) continue;
      if (rec.status === "minor" || rec.status === "fail") {
        checklistRepair += Math.max(0, Number(rec.repair_cost_inr) || 0);
      }
      if (rec.status === "fail" && def.dealbreaker_on_fail) {
        dealbreakers.push(`${def.title}: ${def.red_flag}`);
      }
    }

    state.tco_input.vehicle_type = state.vehicle_type;
    state.tco_input.fuel_type = state.fuel_type;
    state.tco_input.preset_id = state.preset_id;
    state.tco_input.language = state.language;
    state.tco_input.scan_repair_inr = scanRepair;
    state.tco_input.checklist_repair_inr = checklistRepair;
    state.tco_input.has_major_dealbreaker = dealbreakers.length > 0;
    state.tco_input.dealbreaker_reasons = dealbreakers;
    if (state.tco_input.negotiated_price_inr !== null && state.tco_input.negotiated_price_inr !== undefined) {
      const totalImm =
        scanRepair + checklistRepair + (Number(state.tco_input.extra_repair_buffer_inr) || 0);
      state.tco_input.negotiated_price_inr = Math.max(
        0,
        (Number(state.tco_input.asking_price_inr) || 0) - totalImm
      );
    }
  }

  function getInspectionProgress() {
    const relevant = getRelevantSteps();
    const checkedCount = relevant.filter(
      (s) => state.step_results[s.id] && state.step_results[s.id].status !== "pending"
    ).length;
    const scanIssues = ((state.scan_result && state.scan_result.damaged_parts) || []).length;
    const stepIssues = relevant.filter((s) => {
      const r = state.step_results[s.id];
      return r && (r.status === "minor" || r.status === "fail");
    }).length;
    const hasScan = Boolean(state.scan_result && state.scan_result.vehicle_detected !== false);
    const hasExtra = Number(state.tco_input && state.tco_input.extra_repair_buffer_inr) > 0;
    return {
      relevant,
      checkedCount,
      totalCount: relevant.length,
      issueCount: scanIssues + stepIssues,
      hasAnyEvaluation: hasScan || checkedCount > 0 || hasExtra
    };
  }

  function startFreshCheck(silent = false) {
    const lang = (state && state.language) || "en";
    state = defaultSession(lang);
    (pendingMedia.photoPreviews || []).forEach((u) => URL.revokeObjectURL(u));
    pendingMedia = {
      videoFile: null,
      imageFiles: [],
      photoPreviews: [],
      audioMetrics: null,
      plateHint: "",
      userNotes: ""
    };
    activeStepId = null;
    recomputeTCOAndHeader();
    renderAll();
    if (!silent) showToast(ui("reset_toast", "Started a fresh vehicle check."));
  }

  // Mirrors app/tco.py locally so calculations work 100% offline as well
  function calculateTCOLocal(d) {
    const immediateRepairs =
      (Number(d.scan_repair_inr) || 0) +
      (Number(d.checklist_repair_inr) || 0) +
      (Number(d.extra_repair_buffer_inr) || 0);
    const asking = Math.max(0, Number(d.asking_price_inr) || 0);
    const effectivePurchase =
      d.negotiated_price_inr !== null && d.negotiated_price_inr !== undefined
        ? Math.max(0, Number(d.negotiated_price_inr) || 0)
        : asking;
    const targetOffer = Math.max(0, asking - immediateRepairs);
    const suggestedDiscount = Math.max(0, asking - targetOffer);
    const rto = Math.max(0, Number(d.rto_transfer_inr) || 0);
    const firstIns = Math.max(0, Number(d.first_year_insurance_inr) || 0);
    const upfrontTotal = effectivePurchase + immediateRepairs + rto + firstIns;

    const years = Math.min(7, Math.max(1, Number(d.ownership_years) || 3));
    const monthlyKm = Math.max(50, Number(d.monthly_km) || 800);
    const mileage = Math.max(0.5, Number(d.mileage_km_per_unit) || 16);
    const fuelPrice = Math.max(1, Number(d.fuel_price_inr) || 100);
    const annualKm = monthlyKm * 12;
    const annualFuel = Math.round((annualKm / mileage) * fuelPrice);
    const totalFuel = annualFuel * years;

    const age = Number(d.vehicle_age_years) || 0;
    const odo = Number(d.odometer_km) || 0;
    const kmThresh = d.vehicle_type === "two_wheeler" ? 25000 : 50000;
    const kmStep = d.vehicle_type === "two_wheeler" ? 15000 : 25000;
    const wearMult = Math.min(
      1.55,
      1.0 + Math.max(0, age - 3) * 0.04 + Math.max(0, (odo - kmThresh) / kmStep) * 0.06
    );
    const annualMaint = Math.round((Number(d.annual_service_inr) || 0) * wearMult);
    const totalMaint = annualMaint * years;

    const pucYr = d.fuel_type === "ev" ? 0 : d.vehicle_type === "two_wheeler" ? 150 : 250;
    const annualIns = Math.max(0, Number(d.annual_insurance_inr) || 0);
    const totalOngoingInsPuc = annualIns * Math.max(0, years - 1) + pucYr * years;
    const ongoingTotal = totalFuel + totalMaint + totalOngoingInsPuc;
    const grossSpend = upfrontTotal + ongoingTotal;

    const resaleAt = (yr) => {
      if (asking <= 0) return 0;
      let dep = d.vehicle_type === "two_wheeler" ? 0.11 : 0.095;
      if (d.fuel_type === "diesel" && age + yr >= 9) dep += 0.03;
      if (d.fuel_type === "ev" && age + yr >= 7) dep += 0.025;
      const floor = d.vehicle_type === "two_wheeler" ? 0.16 : 0.20;
      return Math.round(asking * Math.max(floor, Math.pow(1 - dep, yr)));
    };

    const estimatedResale = resaleAt(years);
    const netTco = Math.max(0, grossSpend - estimatedResale);
    const totalDistanceKm = annualKm * years;
    const effectiveMonthly = Math.round(netTco / (years * 12));
    const costPerKm = Number((netTco / Math.max(1, totalDistanceKm)).toFixed(2));

    const yearlyProjection = [];
    let cum = upfrontTotal;
    for (let yr = 1; yr <= years; yr++) {
      const yrCost = annualFuel + annualMaint + (yr > 1 ? annualIns : 0) + pucYr;
      cum += yrCost;
      const rv = resaleAt(yr);
      yearlyProjection.push({
        year: yr,
        yearly_running_inr: yrCost,
        cumulative_spend_inr: cum,
        resale_value_inr: rv,
        net_cost_if_sold_inr: Math.max(0, cum - rv)
      });
    }

    const repairRatio = immediateRepairs / Math.max(1, asking);
    const highCap = d.vehicle_type === "two_wheeler" ? 35000 : 140000;
    const reasons = [];
    let verdictCode = "buy";

    if (d.has_major_dealbreaker) {
      verdictCode = "walk_away";
      reasons.push(...(d.dealbreaker_reasons && d.dealbreaker_reasons.length ? d.dealbreaker_reasons : ["reason_major_dealbreaker"]));
    } else if (asking > 0 && (repairRatio >= 0.25 || immediateRepairs >= highCap)) {
      verdictCode = "walk_away";
      reasons.push("reason_repairs_too_high");
    } else if (immediateRepairs > Math.max(1500, Math.floor(0.02 * Math.max(1, asking)))) {
      verdictCode = "negotiate";
      reasons.push("reason_deduct_repairs");
    } else {
      verdictCode = "buy";
      reasons.push("reason_clean_check");
    }

    if (d.fuel_type === "diesel" && age >= 8) reasons.push("reason_old_diesel_rule");
    if (wearMult >= 1.25) reasons.push("reason_high_wear_allowance");

    return {
      asking_price_inr: asking,
      effective_purchase_price_inr: effectivePurchase,
      immediate_repairs_inr: immediateRepairs,
      target_offer_inr: targetOffer,
      suggested_discount_inr: suggestedDiscount,
      rto_transfer_inr: rto,
      first_year_insurance_inr: firstIns,
      upfront_total_inr: upfrontTotal,
      total_fuel_inr: totalFuel,
      total_maintenance_inr: totalMaint,
      total_ongoing_insurance_puc_inr: totalOngoingInsPuc,
      ongoing_total_inr: ongoingTotal,
      gross_spend_inr: grossSpend,
      estimated_resale_inr: estimatedResale,
      net_tco_inr: netTco,
      effective_monthly_inr: effectiveMonthly,
      cost_per_km_inr: costPerKm,
      total_distance_km: totalDistanceKm,
      yearly_projection: yearlyProjection,
      verdict_code: verdictCode,
      verdict_reasons: reasons
    };
  }

  function recomputeTCOAndHeader() {
    syncRepairTotalsAndDealbreakers();
    state.tco_breakdown = calculateTCOLocal(state.tco_input);
    persistLocal();
    renderHeaderAndDealBar();
  }

  function renderHeaderAndDealBar() {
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

    const issueCount = prog.issueCount;
    const badge = document.getElementById("nav-steps-badge");
    if (issueCount > 0) {
      badge.textContent = String(issueCount);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function applyPreset(presetId) {
    const preset = (config.presets || []).find((p) => p.id === presetId);
    if (!preset) return;
    state.preset_id = preset.id;
    state.vehicle_type = preset.vehicle_type;
    state.fuel_type = preset.fuel_type;
    Object.assign(state.tco_input, {
      vehicle_type: preset.vehicle_type,
      fuel_type: preset.fuel_type,
      preset_id: preset.id,
      asking_price_inr: preset.asking_price_inr,
      vehicle_age_years: preset.vehicle_age_years,
      odometer_km: preset.odometer_km,
      monthly_km: preset.monthly_km,
      mileage_km_per_unit: preset.mileage_km_per_unit,
      fuel_price_inr: preset.fuel_price_inr,
      annual_service_inr: preset.annual_service_inr,
      first_year_insurance_inr: preset.first_year_insurance_inr,
      annual_insurance_inr: preset.annual_insurance_inr,
      rto_transfer_inr: preset.rto_transfer_inr
    });
    recomputeTCOAndHeader();
    renderAll();
  }

  function renderScanTab() {
    const container = document.getElementById("tab-scan");
    const presets = config.presets || [];
    const sr = state.scan_result;
    const manualList = MANUAL_PARTS[state.vehicle_type] || MANUAL_PARTS.four_wheeler;
    const taggedParts = (sr && sr.damaged_parts) || [];

    const presetButtons = presets
      .filter((p) => p.vehicle_type === state.vehicle_type)
      .map(
        (p) => `
      <button type="button" class="preset-chip ${state.preset_id === p.id ? "active" : ""}" data-preset="${esc(
          p.id
        )}">
        <strong>${esc(p.label)}</strong>
        <span>${esc(p.examples)}</span>
      </button>`
      )
      .join("");

    let scanReportHtml = "";
    if (sr) {
      const noVehicle = sr.vehicle_detected === false;
      const bannerClass = noVehicle
        ? "alert-warn"
        : sr.do_not_buy_alert
        ? "alert-danger"
        : sr.damaged_parts.length
        ? "alert-warn"
        : "alert-ok";
      const bannerTitle = noVehicle
        ? ui("no_vehicle_banner_title", "No Vehicle Detected in Photos / Video")
        : sr.do_not_buy_alert
        ? ui("do_not_buy_banner_title")
        : sr.damaged_parts.length
        ? ui("scan_minor_banner")
        : ui("scan_clean_banner");

      const reasonsHtml =
        !noVehicle && sr.do_not_buy_alert && sr.do_not_buy_reasons.length
          ? `<ul>${sr.do_not_buy_reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`
          : "";

      const autoSwitchHtml = sr.vehicle_type_auto_corrected
        ? `<div class="auto-switch-note">🔄 ${esc(
            sr.detected_vehicle_type === "four_wheeler"
              ? ui("auto_switched_to_4w")
              : ui("auto_switched_to_2w")
          )}</div>`
        : "";

      const thumbsHtml =
        sr.keyframe_thumbnails && sr.keyframe_thumbnails.length
          ? `<div class="thumb-row">${sr.keyframe_thumbnails
              .map((src) => `<img src="${src}" alt="Scanned frame" />`)
              .join("")}</div>`
          : "";

      const am = sr.analysis_metrics || {};
      const detObjs =
        (am.detected_objects && am.detected_objects.length
          ? am.detected_objects
          : sr.detected_objects || []
        ).join(", ") || "—";
      const proofHtml = Object.keys(am).length
        ? `
        <div class="card">
          <h3 class="card-title">🔬 ${esc(ui("scan_proof_title", "What the Scan Checked"))}</h3>
          <div class="details-grid">
            <div class="detail-item"><span>${esc(ui("proof_detected_label", "Detected Objects"))}</span><strong>${esc(detObjs)}</strong></div>
            <div class="detail-item"><span>${esc(ui("proof_clarity_label", "Sharpness / Light"))}</span><strong>${esc(
          am.sharpness_score ?? "-"
        )} / ${esc(am.brightness_score ?? "-")}</strong></div>
            <div class="detail-item"><span>${esc(ui("proof_rust_label", "Lower Rust Peak"))}</span><strong>${esc(
          am.rust_peak_tile_pct ?? 0
        )}%</strong></div>
            <div class="detail-item"><span>${esc(ui("proof_leak_label", "Underbody Stain"))}</span><strong>${esc(
          am.underbody_stain_pct ?? 0
        )}%</strong></div>
            <div class="detail-item"><span>${esc(ui("proof_smoke_label", "Exhaust Haze"))}</span><strong>${esc(
          am.smoke_haze_pct ?? 0
        )}%</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_frames"))}</span><strong>${esc(
          (sr.vehicle_details && sr.vehicle_details.frames_analyzed) ?? 0
        )}</strong></div>
          </div>
          <p class="muted" style="margin:8px 0 0;font-size:12px">${esc(
            ui("proof_scope_note")
          )}</p>
        </div>`
        : "";

      const d = sr.vehicle_details || {};
      const partsHtml = sr.damaged_parts.length
        ? sr.damaged_parts
            .map(
              (p) => `
            <div class="damage-item sev-${esc(p.severity)}">
              <div>
                <span class="damage-badge">${esc(p.severity === "major" ? ui("btn_fail") : ui("btn_minor"))}</span>
                <div><strong>${esc(p.label)}</strong></div>
                <div class="muted" style="margin:2px 0 0">${esc(p.issue)}</div>
              </div>
              <div style="text-align:right; flex-shrink:0">
                <div style="display:flex;align-items:center;gap:4px;justify-content:flex-end">
                  <span style="font-size:12px;font-weight:700">₹</span>
                  <input type="number" class="inline-cost-input" inputmode="numeric" aria-label="${esc(
                    ui("repair_est_label")
                  )}" data-edit-scan-cost="${esc(p.id)}" value="${esc(p.estimated_repair_inr)}" />
                </div>
                <div>
                  <button type="button" class="btn-sm btn-outline" style="margin-top:4px" data-remove-part="${esc(
                    p.id
                  )}">✕</button>
                </div>
              </div>
            </div>`
            )
            .join("")
        : `<p class="muted">${esc(ui("no_damage_found"))}</p>`;

      const actionButtons = sr.do_not_buy_alert
        ? `
          <div class="grid-2" style="margin-top:10px">
            <button type="button" class="btn btn-danger" id="btn-walk-away-save">${esc(
              ui("stop_walk_away_btn")
            )}</button>
            <button type="button" class="btn btn-outline" id="btn-continue-steps">${esc(
              ui("continue_steps_btn")
            )}</button>
          </div>`
        : `<button type="button" class="btn btn-ok" id="btn-continue-steps" style="margin-top:10px">${esc(
            ui("continue_steps_btn")
          )}</button>`;

      scanReportHtml = `
        <div class="alert-banner ${bannerClass}" id="scan-alert-box">
          <h3>${
            noVehicle
              ? "📷 "
              : sr.do_not_buy_alert
              ? "🛑 "
              : sr.damaged_parts.length
              ? "⚠️ "
              : "✅ "
          }${esc(bannerTitle)}</h3>
          <p style="margin:4px 0 0;font-size:13.5px">${esc(sr.summary_text)}</p>
          ${autoSwitchHtml}
          ${reasonsHtml}
          ${thumbsHtml}
        </div>

        ${
          noVehicle
            ? proofHtml
            : `
        <div class="card">
          <h3 class="card-title">${esc(ui("vehicle_details_title"))} (${esc(
                sr.overall_condition_score
              )}/100)</h3>
          <div class="details-grid">
            <div class="detail-item"><span>${esc(ui("detail_type"))}</span><strong>${esc(
                d.vehicle_type_guess || "-"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_color"))}</span><strong>${esc(
                d.dominant_color || "-"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_plate"))}</span><strong>${esc(
                d.registration_plate_hint || "—"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_state"))}</span><strong>${esc(
                d.state_rto_hint || "—"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_odo"))}</span><strong>${esc(
                d.odometer_hint || formatINR(state.tco_input.odometer_km).replace("₹", "") + " km"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_sound"))}</span><strong>${esc(
                d.engine_sound_status || "—"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_lighting"))}</span><strong>${esc(
                d.lighting_quality || "—"
              )}</strong></div>
            <div class="detail-item"><span>${esc(ui("detail_frames"))}</span><strong>${esc(
                d.frames_analyzed ?? 0
              )}</strong></div>
          </div>
        </div>

        ${proofHtml}

        <div class="card">
          <h3 class="card-title">${esc(ui("damaged_parts_title"))} — ${formatINR(
                sr.total_scan_repair_inr
              )}</h3>
          ${partsHtml}
          ${actionButtons}
        </div>`
        }`;
    }

    const manualPartChips = manualList
      .map((item) => {
        const isTagged = taggedParts.some((p) => p.part === item.part);
        const locPart = (config && config.manual_parts && config.manual_parts[item.part]) || {};
        const label = locPart.label || item.label;
        return `<button type="button" class="part-chip ${isTagged ? "tagged" : ""}" data-manual-part="${esc(
          item.part
        )}">${isTagged ? "✓ " : "+ "}${esc(label)} (${formatINR(item.repair)})</button>`;
      })
      .join("");

    const mediaBadges = [];
    if (pendingMedia.videoFile) {
      mediaBadges.push(
        `<span class="media-pill">🎥 ${esc(pendingMedia.videoFile.name)} (${Math.round(
          pendingMedia.videoFile.size / 1024
        )} KB) <button type="button" class="pill-x" id="btn-clear-video">✕</button></span>`
      );
    }
    if (pendingMedia.imageFiles.length) {
      mediaBadges.push(
        `<span class="media-pill">📸 ${pendingMedia.imageFiles.length} ${esc(
          ui("photos_word", "photo(s)")
        )} <button type="button" class="pill-x" id="btn-clear-photos">${esc(
          ui("clear_media_btn")
        )}</button></span>`
      );
    }

    const photoPreviewHtml = pendingMedia.photoPreviews.length
      ? `<div class="thumb-row">${pendingMedia.photoPreviews
          .map(
            (src, idx) =>
              `<div class="thumb-wrap"><img src="${src}" alt="Photo ${idx + 1}" /><button type="button" class="thumb-del" data-del-photo="${idx}">✕</button></div>`
          )
          .join("")}</div>`
      : "";

    const fuelOptions = state.vehicle_type === "two_wheeler" ? ["petrol", "ev"] : ["petrol", "diesel", "cng", "ev"];
    const hasOptionalScanTools = Boolean(
      pendingMedia.plateHint || pendingMedia.audioMetrics || pendingMedia.userNotes
    );

    container.innerHTML = `
      <div class="card">
        <div class="card-head-row">
          <h2 class="card-title">${esc(ui("setup_title"))}</h2>
          <button type="button" class="mini-link-btn" id="btn-reset-check">↺ ${esc(
            ui("reset_btn", "Reset")
          )}</button>
        </div>
        <div class="field">
          <label>${esc(ui("vehicle_type"))}</label>
          <div class="seg-group">
            <button type="button" class="seg-btn ${
              state.vehicle_type === "two_wheeler" ? "active" : ""
            }" data-vtype="two_wheeler">🏍️ ${esc(ui("two_wheeler"))}</button>
            <button type="button" class="seg-btn ${
              state.vehicle_type === "four_wheeler" ? "active" : ""
            }" data-vtype="four_wheeler">🚗 ${esc(ui("four_wheeler"))}</button>
          </div>
        </div>

        <div class="field">
          <label>${esc(ui("fuel_type"))}</label>
          <div class="${fuelOptions.length === 2 ? "seg-group" : "seg-group-4"}">
            ${fuelOptions
              .map(
                (f) => `
              <button type="button" class="seg-btn ${state.fuel_type === f ? "active" : ""}" data-fuel="${f}">
                ${esc(ui(f))}
              </button>`
              )
              .join("")}
          </div>
        </div>

        <div class="field">
          <label>${esc(ui("quick_preset"))}</label>
          <div class="preset-grid">${presetButtons}</div>
        </div>

        <div class="field">
          <label for="inp-vehicle-name">${esc(ui("vehicle_name"))}</label>
          <input id="inp-vehicle-name" type="text" value="${esc(
            state.title
          )}" placeholder="${esc(ui("vehicle_name_ph"))}" />
        </div>

        <div class="field">
          <label for="inp-asking">${esc(ui("asking_price"))}</label>
          <input id="inp-asking" type="number" inputmode="numeric" value="${esc(
            state.tco_input.asking_price_inr
          )}" />
        </div>

        <div class="grid-2" style="margin-bottom:10px">
          <div class="field" style="margin-bottom:0">
            <label for="inp-age">${esc(ui("age_years"))}</label>
            <input id="inp-age" type="number" inputmode="numeric" value="${esc(
              state.tco_input.vehicle_age_years
            )}" />
          </div>
          <div class="field" style="margin-bottom:0">
            <label for="inp-odo">${esc(ui("odometer_km"))}</label>
            <input id="inp-odo" type="number" inputmode="numeric" value="${esc(
              state.tco_input.odometer_km
            )}" />
          </div>
        </div>
        <button type="button" class="btn btn-outline btn-sm" id="btn-jump-scan">↓ ${esc(
          ui("start_scan_btn")
        )}</button>
      </div>

      <div class="card" id="scan-section">
        <h2 class="card-title">${esc(ui("scan_title"))}</h2>
        <p class="muted">${esc(ui("scan_subtitle"))}</p>
        <p class="muted" style="font-size:12px;color:#0369a1;font-weight:600">💡 ${esc(
          ui("photo_tips")
        )}</p>

        <div class="capture-grid">
          <label class="capture-box">
            <input id="inp-video" type="file" accept="video/*" capture="environment" />
            <span class="capture-icon">🎥</span>
            <span class="capture-text">${esc(ui("record_video"))}</span>
            <span class="capture-sub">MP4 / WebM / MOV</span>
          </label>
          <label class="capture-box">
            <input id="inp-photos" type="file" accept="image/*" capture="environment" multiple />
            <span class="capture-icon">📸</span>
            <span class="capture-text">${esc(ui("take_photos"))}</span>
            <span class="capture-sub">JPG / PNG / WebP (Multi)</span>
          </label>
        </div>

        ${mediaBadges.length ? `<div class="media-pill-row">${mediaBadges.join("")}</div>` : ""}
        ${photoPreviewHtml}

        <button type="button" class="btn btn-accent" id="btn-run-scan">🔍 ${esc(ui("run_scan_btn"))}</button>

        <details class="clean-details" ${hasOptionalScanTools ? "open" : ""}>
          <summary>${esc(ui("optional_scan_tools_title", "Optional: Number Plate, Engine Sound & Notes"))}</summary>
          <div class="clean-details-body">
            <div class="grid-2" style="margin-bottom:10px">
              <div class="field" style="margin-bottom:0">
                <label for="inp-plate">${esc(ui("plate_hint_label"))}</label>
                <input id="inp-plate" type="text" value="${esc(
                  pendingMedia.plateHint || ""
                )}" placeholder="MH12AB1234" />
              </div>
              <div class="field" style="margin-bottom:0">
                <label>&nbsp;</label>
                <button type="button" class="btn btn-outline btn-sm" id="btn-audio-check" style="min-height:44px">
                  🎙️ ${esc(
                    pendingMedia.audioMetrics
                      ? ui("sound_checked_btn", "Sound Checked ✓")
                      : ui("listen_engine_btn", "Listen Engine (5s)")
                  )}
                </button>
              </div>
            </div>

            <div class="field">
              <label for="inp-scan-notes">${esc(ui("scan_notes_label"))}</label>
              <input id="inp-scan-notes" type="text" value="${esc(
                pendingMedia.userNotes || ""
              )}" placeholder="${esc(ui("scan_notes_ph", "e.g. slight dent on left door, cold start..."))}" />
            </div>

            <div class="field" style="margin-bottom:0">
              <label for="inp-gemini-key">${esc(ui("gemini_key_label"))}</label>
              <input id="inp-gemini-key" type="password" placeholder="AIza... (optional)" />
            </div>
          </div>
        </details>

        <div style="margin-top:12px">
          <div class="muted" style="font-size:12px;font-weight:700;margin-bottom:6px">${esc(
            ui("sample_demos_label", "No vehicle nearby? Try a 1-tap demo:")
          )}</div>
          <div class="sample-row" style="margin-bottom:0">
            <button type="button" class="sample-btn" data-sample="clean_scooter">✅ ${esc(
              ui("sample_clean")
            )}</button>
            <button type="button" class="sample-btn" data-sample="minor_bike_wear">🛠️ ${esc(
              ui("sample_minor")
            )}</button>
            <button type="button" class="sample-btn" data-sample="bad_car_smoke_rust">🛑 ${esc(
              ui("sample_bad")
            )}</button>
          </div>
        </div>
      </div>

      ${scanReportHtml}

      <div class="card">
        <h3 class="card-title">${esc(ui("tap_part_title"))}</h3>
        <div class="part-chips">${manualPartChips}</div>
      </div>
    `;

    const resetBtn = document.getElementById("btn-reset-check");
    if (resetBtn) resetBtn.addEventListener("click", () => startFreshCheck(false));

    // Event bindings for tab-scan
    container.querySelectorAll("[data-vtype]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const vt = btn.dataset.vtype;
        state.vehicle_type = vt;
        const match = (config.presets || []).find((p) => p.vehicle_type === vt);
        if (match) applyPreset(match.id);
      });
    });

    container.querySelectorAll("[data-fuel]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.fuel_type = btn.dataset.fuel;
        const match = (config.presets || []).find(
          (p) => p.vehicle_type === state.vehicle_type && p.fuel_type === state.fuel_type
        );
        if (match) {
          applyPreset(match.id);
        } else {
          if (state.fuel_type === "ev") {
            state.tco_input.fuel_price_inr = 8.5;
            state.tco_input.mileage_km_per_unit = state.vehicle_type === "two_wheeler" ? 26 : 7.2;
          } else if (state.fuel_type === "cng") {
            state.tco_input.fuel_price_inr = 79;
            state.tco_input.mileage_km_per_unit = 24;
          } else if (state.fuel_type === "diesel") {
            state.tco_input.fuel_price_inr = 94;
            state.tco_input.mileage_km_per_unit = 18;
          } else {
            state.tco_input.fuel_price_inr = 104;
            state.tco_input.mileage_km_per_unit = state.vehicle_type === "two_wheeler" ? 45 : 16;
          }
          recomputeTCOAndHeader();
          renderAll();
        }
      });
    });

    container.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
    });

    const nameEl = document.getElementById("inp-vehicle-name");
    nameEl.addEventListener("input", () => {
      state.title = nameEl.value;
      state.tco_input.vehicle_name = nameEl.value;
      persistLocal();
    });

    const bindNum = (id, field) => {
      const el = document.getElementById(id);
      el.addEventListener("change", () => {
        state.tco_input[field] = Math.max(0, Number(el.value) || 0);
        recomputeTCOAndHeader();
      });
    };
    bindNum("inp-asking", "asking_price_inr");
    bindNum("inp-age", "vehicle_age_years");
    bindNum("inp-odo", "odometer_km");

    document.getElementById("inp-video").addEventListener("change", (e) => {
      pendingMedia.videoFile = e.target.files[0] || null;
      renderScanTab();
    });

    document.getElementById("inp-photos").addEventListener("change", (e) => {
      const added = Array.from(e.target.files || []);
      for (const f of added) {
        if (pendingMedia.imageFiles.length >= 10) break;
        pendingMedia.imageFiles.push(f);
        pendingMedia.photoPreviews.push(URL.createObjectURL(f));
      }
      renderScanTab();
    });

    const clrVid = document.getElementById("btn-clear-video");
    if (clrVid) {
      clrVid.addEventListener("click", () => {
        pendingMedia.videoFile = null;
        renderScanTab();
      });
    }
    const clrPh = document.getElementById("btn-clear-photos");
    if (clrPh) {
      clrPh.addEventListener("click", () => {
        pendingMedia.photoPreviews.forEach((u) => URL.revokeObjectURL(u));
        pendingMedia.imageFiles = [];
        pendingMedia.photoPreviews = [];
        renderScanTab();
      });
    }
    container.querySelectorAll("[data-del-photo]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.delPhoto);
        if (pendingMedia.photoPreviews[idx]) URL.revokeObjectURL(pendingMedia.photoPreviews[idx]);
        pendingMedia.imageFiles.splice(idx, 1);
        pendingMedia.photoPreviews.splice(idx, 1);
        renderScanTab();
      });
    });

    document.getElementById("inp-plate").addEventListener("input", (e) => {
      pendingMedia.plateHint = e.target.value;
    });
    document.getElementById("inp-scan-notes").addEventListener("input", (e) => {
      pendingMedia.userNotes = e.target.value;
    });
    const jumpScan = document.getElementById("btn-jump-scan");
    if (jumpScan) {
      jumpScan.addEventListener("click", () => {
        const sec = document.getElementById("scan-section");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }

    document.getElementById("btn-audio-check").addEventListener("click", recordEngineAudioCheck);
    document.getElementById("btn-run-scan").addEventListener("click", runRealScan);

    container.querySelectorAll("[data-sample]").forEach((btn) => {
      btn.addEventListener("click", () => runSampleScan(btn.dataset.sample));
    });

    container.querySelectorAll("[data-edit-scan-cost]").forEach((inp) => {
      inp.addEventListener("change", () => {
        if (!state.scan_result) return;
        const partObj = state.scan_result.damaged_parts.find((p) => p.id === inp.dataset.editScanCost);
        if (partObj) {
          partObj.estimated_repair_inr = Math.max(0, Number(inp.value) || 0);
          recomputeTCOAndHeader();
          renderScanTab();
        }
      });
    });

    container.querySelectorAll("[data-remove-part]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (!state.scan_result) return;
        state.scan_result.damaged_parts = state.scan_result.damaged_parts.filter(
          (p) => p.id !== btn.dataset.removePart
        );
        recomputeTCOAndHeader();
        renderScanTab();
      });
    });

    container.querySelectorAll("[data-manual-part]").forEach((btn) => {
      btn.addEventListener("click", () => toggleManualPart(btn.dataset.manualPart));
    });

    const contBtn = document.getElementById("btn-continue-steps");
    if (contBtn) {
      contBtn.addEventListener("click", () => {
        state.current_phase = "walkaround";
        switchTab("steps");
      });
    }
    const walkBtn = document.getElementById("btn-walk-away-save");
    if (walkBtn) {
      walkBtn.addEventListener("click", () => saveCurrentInspection(true));
    }
  }

  function toggleManualPart(partKey) {
    if (!state.scan_result) {
      const canonicalVType =
        state.vehicle_type === "two_wheeler" ? "2-Wheeler (Scooter / Bike)" : "4-Wheeler (Car / SUV)";
      const sd = (config && config.scan_details) || {};
      state.scan_result = {
        scan_id: uid(),
        engine_used: "manual_tag",
        overall_condition_score: 100,
        has_major_problem: false,
        do_not_buy_alert: false,
        do_not_buy_reasons: [],
        summary_text: ui("scan_clean_banner"),
        vehicle_details: {
          vehicle_type_guess: sd[canonicalVType] || canonicalVType,
          body_style_guess: state.vehicle_type === "two_wheeler" ? ui("two_wheeler") : ui("four_wheeler"),
          dominant_color: sd.Unknown || "Unknown",
          frames_analyzed: 0,
          audio_checked: false,
          engine_sound_status: sd["Not checked"] || "Not checked",
          canonical_details: {
            vehicle_type_guess: canonicalVType,
            dominant_color: "Unknown",
            engine_sound_status: "Not checked"
          },
          notes: []
        },
        damaged_parts: [],
        total_scan_repair_inr: 0,
        keyframe_thumbnails: []
      };
    }

    const existing = state.scan_result.damaged_parts.find((p) => p.part === partKey);
    if (existing) {
      state.scan_result.damaged_parts = state.scan_result.damaged_parts.filter(
        (p) => p.part !== partKey
      );
    } else {
      const def = (MANUAL_PARTS[state.vehicle_type] || MANUAL_PARTS.four_wheeler).find(
        (m) => m.part === partKey
      );
      if (def) {
        const locPart = (config && config.manual_parts && config.manual_parts[def.part]) || {};
        state.scan_result.damaged_parts.push({
          id: "tag_" + partKey,
          part: def.part,
          label: locPart.label || def.label,
          severity: def.severity,
          issue: locPart.issue || def.issue,
          estimated_repair_inr: def.repair,
          source: "manual_tag",
          confidence: 1.0
        });
      }
    }

    const hasMajor = state.scan_result.damaged_parts.some((p) => p.severity === "major");
    state.scan_result.has_major_problem = hasMajor;
    state.scan_result.do_not_buy_alert = hasMajor;
    if (hasMajor) {
      state.scan_result.do_not_buy_reasons = state.scan_result.damaged_parts
        .filter((p) => p.severity === "major")
        .map((p) => `${p.label}: ${p.issue}`);
      state.scan_result.summary_text = ui("do_not_buy_banner_sub");
    } else if (state.scan_result.damaged_parts.length) {
      state.scan_result.do_not_buy_reasons = [];
      state.scan_result.summary_text = ui("scan_minor_banner");
    } else {
      state.scan_result.do_not_buy_reasons = [];
      state.scan_result.summary_text = ui("scan_clean_banner");
    }

    recomputeTCOAndHeader();
    renderScanTab();
  }

  async function extractVideoKeyframes(file, count = 6) {
    return new Promise((resolve) => {
      const video = document.createElement("video");
      video.muted = true;
      video.playsInline = true;
      const url = URL.createObjectURL(file);
      video.src = url;

      const cleanup = () => URL.revokeObjectURL(url);
      video.onerror = () => {
        cleanup();
        resolve([]);
      };

      video.onloadedmetadata = async () => {
        const dur = isFinite(video.duration) && video.duration > 0 ? video.duration : 3;
        const blobs = [];
        const canvas = document.createElement("canvas");
        const scale = Math.min(1, 640 / (video.videoWidth || 640));
        canvas.width = Math.max(160, Math.round((video.videoWidth || 640) * scale));
        canvas.height = Math.max(120, Math.round((video.videoHeight || 480) * scale));
        const ctx = canvas.getContext("2d");

        for (let i = 0; i < count; i++) {
          const t = Math.min(dur - 0.05, (dur * (i + 0.5)) / count);
          try {
            await new Promise((res, rej) => {
              const timer = setTimeout(() => rej(new Error("seek timeout")), 1500);
              video.onseeked = () => {
                clearTimeout(timer);
                res();
              };
              video.currentTime = Math.max(0, t);
            });
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.8));
            if (blob) blobs.push(blob);
          } catch (_) {
            break;
          }
        }
        cleanup();
        resolve(blobs);
      };
    });
  }

  async function recordEngineAudioCheck() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showToast("Microphone check not available in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      showToast("Listening to engine for 4 seconds...");
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const src = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);

      const timeData = new Float32Array(analyser.fftSize);
      const freqData = new Uint8Array(analyser.frequencyBinCount);
      let maxCrest = 0;
      let maxHf = 0;
      let maxRms = 0;

      const start = Date.now();
      while (Date.now() - start < 4000) {
        analyser.getFloatTimeDomainData(timeData);
        analyser.getByteFrequencyData(freqData);
        let sumSq = 0;
        let peak = 0;
        for (let i = 0; i < timeData.length; i++) {
          const v = Math.abs(timeData[i]);
          sumSq += v * v;
          if (v > peak) peak = v;
        }
        const rms = Math.sqrt(sumSq / timeData.length) + 1e-6;
        const crest = peak / rms;
        const half = Math.floor(freqData.length / 2);
        let lowE = 0;
        let highE = 0;
        for (let i = 0; i < freqData.length; i++) {
          if (i < half) lowE += freqData[i];
          else highE += freqData[i];
        }
        const hfRatio = highE / (lowE + highE + 1e-6);
        if (crest > maxCrest) maxCrest = crest;
        if (hfRatio > maxHf) maxHf = hfRatio;
        if (rms > maxRms) maxRms = rms;
        await new Promise((r) => setTimeout(r, 150));
      }

      stream.getTracks().forEach((t) => t.stop());
      ctx.close();
      pendingMedia.audioMetrics = {
        checked: true,
        crest_factor: Number(maxCrest.toFixed(2)),
        high_freq_ratio: Number(maxHf.toFixed(2)),
        rms: Number(maxRms.toFixed(3))
      };
      showToast("Engine audio recorded!");
      renderScanTab();
    } catch (_) {
      showToast("Mic permission denied or unavailable.");
    }
  }

  async function runRealScan() {
    if (!pendingMedia.videoFile && !pendingMedia.imageFiles.length) {
      showToast("Pick/record a video or photos first (or try a Sample button below).");
      return;
    }

    const btn = document.getElementById("btn-run-scan");
    btn.disabled = true;
    btn.textContent = ui("scanning_msg");

    try {
      const form = new FormData();
      if (pendingMedia.imageFiles.length) {
        for (const f of pendingMedia.imageFiles.slice(0, 10)) {
          form.append("frames", f, f.name || "photo.jpg");
        }
      }
      if (pendingMedia.videoFile) {
        const extracted = await extractVideoKeyframes(pendingMedia.videoFile, 6);
        if (extracted.length > 0) {
          extracted.forEach((blob, idx) => form.append("frames", blob, `frame_${idx}.jpg`));
        } else {
          form.append("video", pendingMedia.videoFile, pendingMedia.videoFile.name);
        }
      }

      if (pendingMedia.audioMetrics) {
        form.append("audio_metrics_json", JSON.stringify(pendingMedia.audioMetrics));
      }
      form.append("vehicle_type", state.vehicle_type);
      form.append("fuel_type", state.fuel_type);
      form.append("language", state.language);
      form.append("plate_hint", document.getElementById("inp-plate").value || "");
      form.append("odometer_hint", String(state.tco_input.odometer_km || ""));
      form.append("user_notes", document.getElementById("inp-scan-notes").value || "");
      const gKey = (document.getElementById("inp-gemini-key").value || "").trim();
      if (gKey) form.append("gemini_api_key", gKey);

      const res = await fetch("/api/scan/analyze", { method: "POST", body: form });
      if (!res.ok) throw new Error("Scan failed");
      const sr = await res.json();
      state.scan_result = sr;

      if (sr.vehicle_type_auto_corrected && sr.detected_vehicle_type) {
        const newVT = sr.detected_vehicle_type;
        const oldPreset = (config.presets || []).find((p) => p.id === state.preset_id);
        const targetFuel =
          newVT === "two_wheeler" && (state.fuel_type === "diesel" || state.fuel_type === "cng")
            ? "petrol"
            : state.fuel_type;
        const newPreset =
          (config.presets || []).find((p) => p.vehicle_type === newVT && p.fuel_type === targetFuel) ||
          (config.presets || []).find((p) => p.vehicle_type === newVT);

        state.vehicle_type = newVT;
        state.tco_input.vehicle_type = newVT;
        if (newPreset) {
          const userLeftDefaultAsking =
            oldPreset && Number(state.tco_input.asking_price_inr) === Number(oldPreset.asking_price_inr);
          state.fuel_type = newPreset.fuel_type;
          state.preset_id = newPreset.id;
          Object.assign(state.tco_input, {
            fuel_type: newPreset.fuel_type,
            preset_id: newPreset.id,
            mileage_km_per_unit: newPreset.mileage_km_per_unit,
            fuel_price_inr: newPreset.fuel_price_inr,
            annual_service_inr: newPreset.annual_service_inr,
            first_year_insurance_inr: newPreset.first_year_insurance_inr,
            annual_insurance_inr: newPreset.annual_insurance_inr,
            rto_transfer_inr: newPreset.rto_transfer_inr
          });
          if (userLeftDefaultAsking) {
            state.tco_input.asking_price_inr = newPreset.asking_price_inr;
          }
        }
        showToast(
          newVT === "four_wheeler" ? ui("auto_switched_to_4w") : ui("auto_switched_to_2w")
        );
      } else if (sr.vehicle_detected === false) {
        showToast(ui("no_vehicle_banner_title", "No Vehicle Detected"));
      }

      recomputeTCOAndHeader();
      renderAll();
      const box = document.getElementById("scan-alert-box");
      if (box) box.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      showToast("Could not analyze file — check connection or try sample scan.");
      btn.disabled = false;
      btn.textContent = "🔍 " + ui("run_scan_btn");
    }
  }

  async function runSampleScan(sampleId) {
    try {
      let samplePresetId = "scooter_petrol";
      let sampleVType = "two_wheeler";
      let sampleTitle = ui("sample_clean_name", "2022 Honda Activa 6G (Sample)");
      let sampleOdo = 14500;
      let sampleAge = 3;
      let samplePrice = 48000;
      let samplePlate = "TN09 XX 3104";

      if (sampleId === "minor_bike_wear") {
        samplePresetId = "bike_petrol";
        sampleVType = "two_wheeler";
        sampleTitle = ui("sample_minor_name", "2021 Bajaj Pulsar 150 (Sample)");
        sampleOdo = 24100;
        sampleAge = 4;
        samplePrice = 65000;
        samplePlate = "KA05 XX 7719";
      } else if (sampleId === "bad_car_smoke_rust") {
        samplePresetId = "hatchback_petrol";
        sampleVType = "four_wheeler";
        sampleTitle = ui("sample_bad_name", "2019 Maruti Swift (Sample)");
        sampleOdo = 68400;
        sampleAge = 6;
        samplePrice = 360000;
        samplePlate = "MH12 XX 4821";
      }

      const res = await fetch(
        `/api/scan/sample/${encodeURIComponent(sampleId)}?lang=${encodeURIComponent(
          state.language
        )}&vehicle_type=${encodeURIComponent(sampleVType)}`
      );
      if (!res.ok) throw new Error("Sample failed");
      const scanData = await res.json();

      // Clear stale checklist repairs from prior vehicle checks so sample math is exact
      const preset = (config.presets || []).find((p) => p.id === samplePresetId);
      state.step_results = {};
      activeStepId = null;
      state.vehicle_type = sampleVType;
      state.fuel_type = "petrol";
      state.preset_id = samplePresetId;
      state.title = sampleTitle;
      if (preset) {
        Object.assign(state.tco_input, {
          vehicle_type: preset.vehicle_type,
          fuel_type: preset.fuel_type,
          preset_id: preset.id,
          mileage_km_per_unit: preset.mileage_km_per_unit,
          fuel_price_inr: preset.fuel_price_inr,
          annual_service_inr: preset.annual_service_inr,
          first_year_insurance_inr: preset.first_year_insurance_inr,
          annual_insurance_inr: preset.annual_insurance_inr,
          rto_transfer_inr: preset.rto_transfer_inr
        });
      }
      state.tco_input.vehicle_name = sampleTitle;
      state.tco_input.asking_price_inr = samplePrice;
      state.tco_input.vehicle_age_years = sampleAge;
      state.tco_input.odometer_km = sampleOdo;
      state.tco_input.negotiated_price_inr = null;
      state.tco_input.extra_repair_buffer_inr = 0;
      pendingMedia.plateHint = samplePlate;
      pendingMedia.userNotes = "";

      state.scan_result = scanData;
      recomputeTCOAndHeader();
      renderAll();
      const box = document.getElementById("scan-alert-box");
      if (box) box.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (_) {
      showToast("Failed to load sample scan.");
    }
  }

  function renderStepsTab() {
    const container = document.getElementById("tab-steps");
    const phases = (config && config.phases) || [];
    const relevantSteps = getRelevantSteps();
    const wizardPhases = phases.filter((p) => !p.is_scan_phase);

    if (!wizardPhases.some((p) => p.id === state.current_phase)) {
      state.current_phase = wizardPhases[0] ? wizardPhases[0].id : "walkaround";
    }

    const phaseSteps = relevantSteps.filter((s) => s.phase_id === state.current_phase);
    if (!phaseSteps.some((s) => s.id === activeStepId)) {
      activeStepId = phaseSteps[0] ? phaseSteps[0].id : null;
    }

    const currentStep = phaseSteps.find((s) => s.id === activeStepId) || phaseSteps[0];
    const stepIndex = phaseSteps.findIndex((s) => currentStep && s.id === currentStep.id);

    const completedAll = relevantSteps.filter(
      (s) => state.step_results[s.id] && state.step_results[s.id].status !== "pending"
    ).length;
    const pct = relevantSteps.length ? Math.round((completedAll / relevantSteps.length) * 100) : 0;

    const scanDone = Boolean(state.scan_result);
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
    if (backScan) backScan.addEventListener("click", () => switchTab("scan"));

    container.querySelectorAll("[data-phase]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.current_phase = btn.dataset.phase;
        activeStepId = null;
        persistLocal();
        renderStepsTab();
      });
    });

    container.querySelectorAll("[data-step-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeStepId = btn.dataset.stepJump;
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
          activeStepId = phaseSteps[stepIndex - 1].id;
          renderStepsTab();
        } else {
          const pIdx = wizardPhases.findIndex((p) => p.id === state.current_phase);
          if (pIdx > 0) {
            state.current_phase = wizardPhases[pIdx - 1].id;
            const prevPhaseSteps = relevantSteps.filter((s) => s.phase_id === state.current_phase);
            activeStepId = prevPhaseSteps.length ? prevPhaseSteps[prevPhaseSteps.length - 1].id : null;
            renderStepsTab();
          } else {
            switchTab("scan");
          }
        }
      });
    }

    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        if (stepIndex < phaseSteps.length - 1) {
          activeStepId = phaseSteps[stepIndex + 1].id;
          renderStepsTab();
        } else {
          const pIdx = wizardPhases.findIndex((p) => p.id === state.current_phase);
          if (pIdx < wizardPhases.length - 1) {
            state.current_phase = wizardPhases[pIdx + 1].id;
            activeStepId = null;
            renderStepsTab();
          } else {
            switchTab("cost");
          }
        }
      });
    }
  }

  function renderCostTab() {
    const container = document.getElementById("tab-cost");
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
        <p style="margin:0 0 10px;font-size:13.5px">${esc(
          ui("pending_verdict_sub")
        )}</p>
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
      startChkBtn.addEventListener("click", () => switchTab("scan"));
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
        state.tco_input[key] = isFloat ? Math.max(0.5, Number(el.value) || 1) : Math.max(0, Number(el.value) || 0);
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

  async function saveCurrentInspection(goToSaved) {
    recomputeTCOAndHeader();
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
      await fetch("/api/inspections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(record)
      });
    } catch (_) {}

    showToast(ui("saved_toast"));
    if (goToSaved) switchTab("saved");
    else renderSavedTab();
  }

  async function renderSavedTab() {
    const container = document.getElementById("tab-saved");
    let items = [];
    try {
      items = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]");
    } catch (_) {}

    try {
      const res = await fetch("/api/inspections");
      if (res.ok) {
        const serverItems = await res.json();
        const byId = new Map();
        serverItems.forEach((x) => byId.set(x.id, x));
        items.forEach((x) => {
          if (!byId.has(x.id)) byId.set(x.id, x);
        });
        items = Array.from(byId.values()).sort((a, b) =>
          String(b.updated_at || "").localeCompare(String(a.updated_at || ""))
        );
      }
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
              Boolean(item.scan_result) ||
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
      switchTab("scan");
    });

    container.querySelectorAll("[data-load-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const found = items.find((x) => x.id === btn.dataset.loadId);
        if (found) {
          state = found;
          relocalizeScanInState();
          recomputeTCOAndHeader();
          renderAll();
          showToast(ui("loaded_toast", "Loaded saved check."));
          switchTab("cost");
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
          await fetch(`/api/inspections/${encodeURIComponent(id)}`, { method: "DELETE" });
        } catch (_) {}
        renderSavedTab();
      });
    });
  }

  function buildReportSummaryText() {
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

  function switchTab(tab) {
    activeTab = tab;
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

  function renderAll() {
    renderHeaderAndDealBar();
    renderScanTab();
    renderStepsTab();
    renderCostTab();
    renderSavedTab();
  }

  function relocalizeScanInState() {
    const sr = state && state.scan_result;
    if (!sr || sr.engine_used === "local_cv_plus_gemini") return;
    const scanTexts = (config && config.scan_texts) || {};
    const manualMap = (config && config.manual_parts) || {};
    const scanDetailsMap = (config && config.scan_details) || {};
    const stepMap = Object.fromEntries(((config && config.steps) || []).map((s) => [s.id, s]));
    const sampleMap = {
      sample_smoke: "scan_smoke_major",
      sample_rust: "scan_rust_major",
      sample_bumper: "scan_scuffs",
      sample_fork: "scan_leak_minor"
    };
    const reasons = [];
    sr.damaged_parts.forEach((p) => {
      if (p.id && p.id.startsWith("tag_")) {
        const partKey = p.part || p.id.slice(4);
        if (manualMap[partKey]) {
          p.label = manualMap[partKey].label || p.label;
          p.issue = manualMap[partKey].issue || p.issue;
        }
      } else if (p.id === "sample_tire" && stepMap.walk_tires) {
        p.label = stepMap.walk_tires.title;
        p.issue = stepMap.walk_tires.red_flag;
      } else {
        const mapped = sampleMap[p.id] || p.id;
        if (scanTexts[mapped + "_label"]) p.label = scanTexts[mapped + "_label"];
        if (scanTexts[mapped + "_issue"]) p.issue = scanTexts[mapped + "_issue"];
      }
      if (p.severity === "major") reasons.push(`${p.label}: ${p.issue}`);
    });
    if (sr.vehicle_detected === false) {
      sr.summary_text = ui("no_vehicle_banner_sub", sr.summary_text);
    } else if (sr.has_major_problem && scanTexts.summary_major) {
      sr.summary_text = scanTexts.summary_major;
      if (reasons.length) sr.do_not_buy_reasons = reasons;
    } else if (sr.damaged_parts.length && scanTexts.summary_minor) {
      sr.summary_text = scanTexts.summary_minor;
    } else if (scanTexts.summary_clean) {
      sr.summary_text = scanTexts.summary_clean;
    }

    const det = sr.vehicle_details;
    if (det) {
      if (!det.canonical_details) {
        det.canonical_details = {
          vehicle_type_guess: det.vehicle_type_guess || "",
          dominant_color: det.dominant_color || "",
          lighting_quality: det.lighting_quality || "",
          engine_sound_status: det.engine_sound_status || ""
        };
      }
      const c = det.canonical_details;
      if (c.vehicle_type_guess && scanDetailsMap[c.vehicle_type_guess]) {
        det.vehicle_type_guess = scanDetailsMap[c.vehicle_type_guess];
      }
      if (c.dominant_color && scanDetailsMap[c.dominant_color]) {
        det.dominant_color = scanDetailsMap[c.dominant_color];
      }
      if (c.lighting_quality && scanDetailsMap[c.lighting_quality]) {
        det.lighting_quality = scanDetailsMap[c.lighting_quality];
      }
      if (c.engine_sound_status && scanDetailsMap[c.engine_sound_status]) {
        det.engine_sound_status = scanDetailsMap[c.engine_sound_status];
      }
    }
  }

  async function init() {
    const saved = loadLocalSession();
    state = saved || defaultSession("en");
    await loadConfig(state.language || "en");
    relocalizeScanInState();
    recomputeTCOAndHeader();
    renderAll();

    document.getElementById("lang-select").addEventListener("change", async (e) => {
      state.language = e.target.value;
      await loadConfig(state.language);
      relocalizeScanInState();
      recomputeTCOAndHeader();
      renderAll();
    });

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.getElementById("live-deal-bar").addEventListener("click", () => switchTab("cost"));
    window.addEventListener("online", () => {
      if (activeTab === "saved") renderSavedTab();
    });
    window.addEventListener("offline", () => {
      if (activeTab === "saved") renderSavedTab();
    });

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
