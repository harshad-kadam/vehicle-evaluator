from __future__ import annotations

from typing import Dict, List
from app.models import TCOBreakdown, TCOInput


def _estimate_wear_multiplier(vehicle_age_years: int, odometer_km: int, vehicle_type: str) -> float:
    """Compute realistic extra maintenance multiplier for older / high-km Indian vehicles."""
    age_factor = max(0, vehicle_age_years - 3) * 0.04
    km_threshold = 25000 if vehicle_type == "two_wheeler" else 50000
    km_step = 15000 if vehicle_type == "two_wheeler" else 25000
    km_factor = max(0.0, (odometer_km - km_threshold) / km_step) * 0.06
    return min(1.55, 1.0 + age_factor + km_factor)


def _estimate_resale_value(
    asking_price: int,
    vehicle_type: str,
    fuel_type: str,
    vehicle_age_years: int,
    ownership_years: int,
) -> int:
    """Estimate realistic Indian resale value after N years of ownership."""
    if asking_price <= 0:
        return 0

    annual_dep = 0.11 if vehicle_type == "two_wheeler" else 0.095
    if fuel_type == "diesel" and vehicle_age_years + ownership_years >= 9:
        # Diesel resale drops faster near 10-year NCR/city rules
        annual_dep += 0.03
    if fuel_type == "ev" and vehicle_age_years + ownership_years >= 7:
        # Battery warranty horizon effect
        annual_dep += 0.025

    retained = (1.0 - annual_dep) ** ownership_years
    # Scrap/floor value for running vehicle
    floor_ratio = 0.16 if vehicle_type == "two_wheeler" else 0.20
    return int(round(asking_price * max(floor_ratio, retained)))


def calculate_tco(data: TCOInput) -> TCOBreakdown:
    """Calculate full single-vehicle Indian TCO and plain-language buy/negotiate/walk verdict."""
    immediate_repairs = (
        data.scan_repair_inr
        + data.checklist_repair_inr
        + data.extra_repair_buffer_inr
    )
    effective_purchase = (
        data.negotiated_price_inr
        if data.negotiated_price_inr is not None
        else data.asking_price_inr
    )
    target_offer = max(0, data.asking_price_inr - immediate_repairs)
    suggested_discount = max(0, data.asking_price_inr - target_offer)

    upfront_total = (
        effective_purchase
        + immediate_repairs
        + data.rto_transfer_inr
        + data.first_year_insurance_inr
    )

    total_distance_km = data.monthly_km * 12 * data.ownership_years
    annual_km = data.monthly_km * 12
    annual_fuel_inr = int(
        round((annual_km / max(data.mileage_km_per_unit, 0.5)) * data.fuel_price_inr)
    )
    total_fuel_inr = annual_fuel_inr * data.ownership_years

    wear_mult = _estimate_wear_multiplier(
        data.vehicle_age_years, data.odometer_km, data.vehicle_type
    )
    annual_maint_effective = int(round(data.annual_service_inr * wear_mult))
    total_maintenance_inr = annual_maint_effective * data.ownership_years

    puc_per_year = 0 if data.fuel_type == "ev" else (150 if data.vehicle_type == "two_wheeler" else 250)
    renewal_years = max(0, data.ownership_years - 1)
    total_ongoing_insurance_puc = (
        data.annual_insurance_inr * renewal_years
        + puc_per_year * data.ownership_years
    )

    ongoing_total = total_fuel_inr + total_maintenance_inr + total_ongoing_insurance_puc
    gross_spend = upfront_total + ongoing_total

    estimated_resale = _estimate_resale_value(
        data.asking_price_inr,
        data.vehicle_type,
        data.fuel_type,
        data.vehicle_age_years,
        data.ownership_years,
    )
    net_tco = max(0, gross_spend - estimated_resale)

    total_months = data.ownership_years * 12
    effective_monthly = int(round(net_tco / max(1, total_months)))
    cost_per_km = round(net_tco / max(1, total_distance_km), 2)

    yearly_projection: List[Dict[str, int]] = []
    cumulative = upfront_total
    for yr in range(1, data.ownership_years + 1):
        yr_ins = data.annual_insurance_inr if yr > 1 else 0
        yr_cost = annual_fuel_inr + annual_maint_effective + yr_ins + puc_per_year
        cumulative += yr_cost
        yr_resale = _estimate_resale_value(
            data.asking_price_inr,
            data.vehicle_type,
            data.fuel_type,
            data.vehicle_age_years,
            yr,
        )
        yearly_projection.append(
            {
                "year": yr,
                "yearly_running_inr": yr_cost,
                "cumulative_spend_inr": cumulative,
                "resale_value_inr": yr_resale,
                "net_cost_if_sold_inr": max(0, cumulative - yr_resale),
            }
        )

    verdict_reasons: List[str] = []
    repair_ratio = immediate_repairs / max(1, data.asking_price_inr)
    high_repair_cap = 35000 if data.vehicle_type == "two_wheeler" else 140000

    if data.has_major_dealbreaker:
        verdict_code = "walk_away"
        verdict_reasons.extend(data.dealbreaker_reasons or ["reason_major_dealbreaker"])
    elif data.asking_price_inr > 0 and (repair_ratio >= 0.25 or immediate_repairs >= high_repair_cap):
        verdict_code = "walk_away"
        verdict_reasons.append("reason_repairs_too_high")
    elif immediate_repairs > max(1500, int(0.02 * max(1, data.asking_price_inr))):
        verdict_code = "negotiate"
        verdict_reasons.append("reason_deduct_repairs")
    else:
        verdict_code = "buy"
        verdict_reasons.append("reason_clean_check")

    if data.fuel_type == "diesel" and data.vehicle_age_years >= 8:
        verdict_reasons.append("reason_old_diesel_rule")
    if wear_mult >= 1.25:
        verdict_reasons.append("reason_high_wear_allowance")

    return TCOBreakdown(
        asking_price_inr=data.asking_price_inr,
        effective_purchase_price_inr=effective_purchase,
        immediate_repairs_inr=immediate_repairs,
        target_offer_inr=target_offer,
        suggested_discount_inr=suggested_discount,
        rto_transfer_inr=data.rto_transfer_inr,
        first_year_insurance_inr=data.first_year_insurance_inr,
        upfront_total_inr=upfront_total,
        total_fuel_inr=total_fuel_inr,
        total_maintenance_inr=total_maintenance_inr,
        total_ongoing_insurance_puc_inr=total_ongoing_insurance_puc,
        ongoing_total_inr=ongoing_total,
        gross_spend_inr=gross_spend,
        estimated_resale_inr=estimated_resale,
        net_tco_inr=net_tco,
        effective_monthly_inr=effective_monthly,
        cost_per_km_inr=cost_per_km,
        total_distance_km=total_distance_km,
        yearly_projection=yearly_projection,
        verdict_code=verdict_code,
        verdict_reasons=verdict_reasons,
    )
