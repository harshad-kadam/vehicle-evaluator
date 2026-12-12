from app.schemas.inspection import TCOInput
from app.services.tco_service import calculate_tco


def test_clean_vehicle_buy_verdict():
    inp = TCOInput(
        vehicle_type="four_wheeler",
        fuel_type="petrol",
        asking_price_inr=420000,
        vehicle_age_years=3,
        odometer_km=28000,
        ownership_years=3,
        monthly_km=800,
        mileage_km_per_unit=16.0,
        fuel_price_inr=104.0,
        annual_service_inr=7500,
        first_year_insurance_inr=11500,
        annual_insurance_inr=9800,
        rto_transfer_inr=4000,
        scan_repair_inr=0,
        checklist_repair_inr=0,
    )
    out = calculate_tco(inp)
    assert out.verdict_code == "buy"
    assert out.target_offer_inr == 420000
    assert out.immediate_repairs_inr == 0
    assert out.upfront_total_inr == 420000 + 4000 + 11500
    assert out.net_tco_inr > 0
    assert out.effective_monthly_inr == round(out.net_tco_inr / 36)
    assert len(out.yearly_projection) == 3


def test_minor_repairs_trigger_negotiate_and_lower_target_offer():
    inp = TCOInput(
        vehicle_type="two_wheeler",
        fuel_type="petrol",
        asking_price_inr=60000,
        scan_repair_inr=3200,
        checklist_repair_inr=2800,
    )
    out = calculate_tco(inp)
    assert out.immediate_repairs_inr == 6000
    assert out.target_offer_inr == 54000
    assert out.suggested_discount_inr == 6000
    assert out.verdict_code == "negotiate"


def test_high_repairs_trigger_walk_away():
    inp = TCOInput(
        vehicle_type="four_wheeler",
        fuel_type="petrol",
        asking_price_inr=300000,
        scan_repair_inr=55000,
        checklist_repair_inr=30000,
    )
    out = calculate_tco(inp)
    assert out.verdict_code == "walk_away"
    assert "reason_repairs_too_high" in out.verdict_reasons


def test_major_dealbreaker_forces_walk_away_even_with_low_repair_number():
    inp = TCOInput(
        vehicle_type="two_wheeler",
        fuel_type="ev",
        asking_price_inr=85000,
        has_major_dealbreaker=True,
        dealbreaker_reasons=["Chassis frame rust"],
    )
    out = calculate_tco(inp)
    assert out.verdict_code == "walk_away"
    assert "Chassis frame rust" in out.verdict_reasons
    # EV should have 0 PUC fees in ongoing insurance+PUC
    assert out.total_ongoing_insurance_puc_inr == inp.annual_insurance_inr * (inp.ownership_years - 1)


def test_old_diesel_adds_resale_rule_note():
    inp = TCOInput(
        vehicle_type="four_wheeler",
        fuel_type="diesel",
        asking_price_inr=500000,
        vehicle_age_years=8,
        odometer_km=95000,
    )
    out = calculate_tco(inp)
    assert "reason_old_diesel_rule" in out.verdict_reasons
    assert "reason_high_wear_allowance" in out.verdict_reasons


def test_negotiated_price_lowers_upfront_and_net_tco():
    base_inp = TCOInput(
        vehicle_type="four_wheeler",
        fuel_type="petrol",
        asking_price_inr=420000,
        scan_repair_inr=15000,
    )
    at_asking = calculate_tco(base_inp)
    at_offer = calculate_tco(base_inp.model_copy(update={"negotiated_price_inr": at_asking.target_offer_inr}))
    assert at_offer.effective_purchase_price_inr == 405000
    assert at_asking.upfront_total_inr - at_offer.upfront_total_inr == 15000
    assert at_asking.net_tco_inr - at_offer.net_tco_inr == 15000
