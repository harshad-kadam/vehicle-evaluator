import { fetchConfigBundle } from "./api.js";
import { LOCALE_CACHE_PREFIX, STORAGE_KEY } from "./constants.js";
import { calculateTCOLocal, showToast, uid } from "./utils.js";

export const appStore = {
  config: null,
  state: null,
  pendingMedia: {
    videoFile: null,
    imageFiles: [],
    photoPreviews: [],
    audioMetrics: null,
    plateHint: "",
    userNotes: ""
  },
  activeTab: "scan",
  activeStepId: null
};

const hooks = {
  renderAll: () => {},
  renderHeaderAndDealBar: () => {},
  switchTab: () => {}
};

export function registerViewHooks(nextHooks) {
  Object.assign(hooks, nextHooks);
}

export function requestRenderAll() {
  hooks.renderAll();
}

export function navigateTab(tab) {
  hooks.switchTab(tab);
}

export function ui(key, fallback) {
  return (appStore.config && appStore.config.ui && appStore.config.ui[key]) || fallback || key;
}

export function defaultSession(lang = "en") {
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

export function persistLocal() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(appStore.state));
  } catch (_) {}
}

export function loadLocalSession() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw);
  } catch (_) {}
  return null;
}

export async function loadConfig(lang) {
  try {
    const data = await fetchConfigBundle(lang);
    appStore.config = data;
    try {
      localStorage.setItem(LOCALE_CACHE_PREFIX + lang, JSON.stringify(data));
    } catch (_) {}
    return;
  } catch (_) {}

  try {
    const cached = localStorage.getItem(LOCALE_CACHE_PREFIX + lang);
    if (cached) {
      appStore.config = JSON.parse(cached);
    }
  } catch (_) {}
}

export function getRelevantSteps() {
  const { config, state } = appStore;
  if (!config || !config.steps) return [];
  return config.steps.filter(
    (s) => s.vehicle_types.includes(state.vehicle_type) && s.fuel_types.includes(state.fuel_type)
  );
}

export function syncRepairTotalsAndDealbreakers() {
  const state = appStore.state;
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
    dealbreakers.push(...(reasons.length ? reasons : ["Major issue detected in vehicle video scan."]));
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

  if (
    state.tco_input.negotiated_price_inr !== null &&
    state.tco_input.negotiated_price_inr !== undefined
  ) {
    const totalImm =
      scanRepair + checklistRepair + (Number(state.tco_input.extra_repair_buffer_inr) || 0);
    state.tco_input.negotiated_price_inr = Math.max(
      0,
      (Number(state.tco_input.asking_price_inr) || 0) - totalImm
    );
  }
}

export function getInspectionProgress() {
  const state = appStore.state;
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

export function recomputeTCOAndHeader() {
  syncRepairTotalsAndDealbreakers();
  appStore.state.tco_breakdown = calculateTCOLocal(appStore.state.tco_input);
  persistLocal();
  hooks.renderHeaderAndDealBar();
}

export function startFreshCheck(silent = false) {
  const lang = (appStore.state && appStore.state.language) || "en";
  appStore.state = defaultSession(lang);
  (appStore.pendingMedia.photoPreviews || []).forEach((u) => URL.revokeObjectURL(u));
  appStore.pendingMedia = {
    videoFile: null,
    imageFiles: [],
    photoPreviews: [],
    audioMetrics: null,
    plateHint: "",
    userNotes: ""
  };
  appStore.activeStepId = null;
  recomputeTCOAndHeader();
  hooks.renderAll();
  if (!silent) showToast(ui("reset_toast", "Started a fresh vehicle check."));
}

export function applyPreset(presetId) {
  const preset = ((appStore.config && appStore.config.presets) || []).find((p) => p.id === presetId);
  if (!preset) return;
  appStore.state.preset_id = preset.id;
  appStore.state.vehicle_type = preset.vehicle_type;
  appStore.state.fuel_type = preset.fuel_type;
  Object.assign(appStore.state.tco_input, {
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
  hooks.renderAll();
}

export function relocalizeScanInState() {
  const sr = appStore.state && appStore.state.scan_result;
  const config = appStore.config;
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
