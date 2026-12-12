export function uid() {
  return "chk_" + Math.random().toString(36).slice(2, 10);
}

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function formatINR(num) {
  const n = Math.round(Number(num) || 0);
  return "₹" + n.toLocaleString("en-IN");
}

let toastTimer = null;

export function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
}

export async function extractVideoKeyframes(file, count = 6) {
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

// Mirrors app/services/tco_service.py locally for 100% offline calculations
export function calculateTCOLocal(d) {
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
    reasons.push(
      ...(d.dealbreaker_reasons && d.dealbreaker_reasons.length
        ? d.dealbreaker_reasons
        : ["reason_major_dealbreaker"])
    );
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
