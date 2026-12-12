export const STORAGE_KEY = "gaadicheck_active_v1";
export const SAVED_KEY = "gaadicheck_saved_v1";
export const LOCALE_CACHE_PREFIX = "gaadicheck_locale_v5_";

export const MANUAL_PARTS = {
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
