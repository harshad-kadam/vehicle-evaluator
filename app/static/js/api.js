export async function fetchConfigBundle(lang) {
  const res = await fetch(`/api/config?lang=${encodeURIComponent(lang)}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to load config");
  return res.json();
}

export async function analyzeScanMedia(formData) {
  const res = await fetch("/api/scan/analyze", { method: "POST", body: formData });
  if (!res.ok) throw new Error("Scan failed");
  return res.json();
}

export async function fetchSampleScan(sampleId, lang, vehicleType) {
  const url = `/api/scan/sample/${encodeURIComponent(sampleId)}?lang=${encodeURIComponent(
    lang
  )}&vehicle_type=${encodeURIComponent(vehicleType)}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error("Sample scan failed");
  return res.json();
}

export async function listServerInspections() {
  const res = await fetch("/api/inspections");
  if (!res.ok) throw new Error("Failed to list inspections");
  return res.json();
}

export async function saveServerInspection(record) {
  const res = await fetch("/api/inspections", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(record)
  });
  if (!res.ok) throw new Error("Failed to save inspection");
  return res.json();
}

export async function deleteServerInspection(id) {
  await fetch(`/api/inspections/${encodeURIComponent(id)}`, { method: "DELETE" });
}
