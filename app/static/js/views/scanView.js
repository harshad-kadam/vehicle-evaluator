import { analyzeScanMedia, fetchSampleScan } from "../api.js";
import { MANUAL_PARTS } from "../constants.js";
import {
  applyPreset,
  appStore,
  navigateTab,
  persistLocal,
  recomputeTCOAndHeader,
  requestRenderAll,
  startFreshCheck,
  ui
} from "../store.js";
import { esc, extractVideoKeyframes, formatINR, showToast, uid } from "../utils.js";
import { saveCurrentInspection } from "./savedView.js";

function toggleManualPart(partKey) {
  const { config, state } = appStore;
  if (!state.scan_result) {
    const canonicalVType =
      state.vehicle_type === "two_wheeler" ? "2-Wheeler (Scooter / Bike)" : "4-Wheeler (Car / SUV)";
    const sd = (config && config.scan_details) || {};
    state.scan_result = {
      scan_id: uid(),
      engine_used: "manual_tag",
      overall_condition_score: 100,
      vehicle_detected: true,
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
    appStore.pendingMedia.audioMetrics = {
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
  const { config, pendingMedia, state } = appStore;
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

    const sr = await analyzeScanMedia(form);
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
      showToast(newVT === "four_wheeler" ? ui("auto_switched_to_4w") : ui("auto_switched_to_2w"));
    } else if (sr.vehicle_detected === false) {
      showToast(ui("no_vehicle_banner_title", "No Vehicle Detected"));
    }

    recomputeTCOAndHeader();
    requestRenderAll();
    const box = document.getElementById("scan-alert-box");
    if (box) box.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (_) {
    showToast("Could not analyze file — check connection or try sample scan.");
    btn.disabled = false;
    btn.textContent = "🔍 " + ui("run_scan_btn");
  }
}

async function runSampleScan(sampleId) {
  const { config, pendingMedia, state } = appStore;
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

    const scanData = await fetchSampleScan(sampleId, state.language, sampleVType);
    const preset = (config.presets || []).find((p) => p.id === samplePresetId);

    state.step_results = {};
    appStore.activeStepId = null;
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
    requestRenderAll();
    const box = document.getElementById("scan-alert-box");
    if (box) box.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (_) {
    showToast("Failed to load sample scan.");
  }
}

export function renderScanTab() {
  const container = document.getElementById("tab-scan");
  const { config, pendingMedia, state } = appStore;
  const presets = (config && config.presets) || [];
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
        <p class="muted" style="margin:8px 0 0;font-size:12px">${esc(ui("proof_scope_note"))}</p>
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
        requestRenderAll();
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
      navigateTab("steps");
    });
  }
  const walkBtn = document.getElementById("btn-walk-away-save");
  if (walkBtn) {
    walkBtn.addEventListener("click", () => saveCurrentInspection(true));
  }
}
