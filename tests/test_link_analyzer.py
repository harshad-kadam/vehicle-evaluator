from app.data.i18n import SUPPORTED_LANGUAGES, localize_link_result
from app.link_analyzer import _is_safe_public_url, analyze_listing_from_parts


def test_true_value_eeco_solapur_slug_analysis():
    res = analyze_listing_from_parts(
        url="https://www.marutisuzukitruevalue.com/buy-car/eeco-in-solapur-2019/b26020147230",
        html="<p>Available at Solapur dealer.</p>",
        fetch_status="js_rendered_partial",
    )
    assert res.transmission is None
    assert res.platform_name == "Maruti Suzuki True Value"
    assert res.listing_id == "b26020147230"
    assert res.brand == "Maruti Suzuki"
    assert res.model == "Eeco"
    assert res.year == 2019
    assert res.vehicle_age_years == 7
    assert res.city == "Solapur"
    assert res.state_rto_hint == "MH13 (Maharashtra)"
    assert res.estimated_fair_min_inr is not None
    assert res.estimated_fair_max_inr is not None
    assert res.needs_manual_price_km is True
    assert any("CNG" in w for w in res.model_watchouts)
    for lang in SUPPORTED_LANGUAGES:
        loc = localize_link_result(res, lang)
        if lang != "en":
            assert loc.summary_text != res.summary_text
            assert loc.platform_tips != res.platform_tips
            assert loc.model_watchouts != res.model_watchouts


def test_true_value_link_with_pasted_listing_text():
    res = analyze_listing_from_parts(
        url="https://www.marutisuzukitruevalue.com/buy-car/eeco-in-solapur-2019/b26020147230",
        pasted_text="Maruti Suzuki Eeco 5 STR AC CNG · ₹ 3,85,000 · 54,200 km · 1st Owner · Manual",
        fetch_status="js_rendered_partial",
    )
    assert res.fuel_type == "cng"
    assert res.asking_price_inr == 385000
    assert res.odometer_km == 54200
    assert res.owner_count == "1st Owner"
    assert res.transmission == "Manual"
    assert res.needs_manual_price_km is False
    assert res.price_verdict in {"fair", "high", "suspiciously_low"}


def test_jsonld_ssr_listing_extraction_and_suspicious_low_warning():
    html = """
    <html>
      <head>
        <title>Used 2021 Maruti Suzuki Swift VXi in Pune</title>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "Car",
          "brand": {"@type": "Brand", "name": "Maruti Suzuki"},
          "model": "Swift",
          "vehicleModelDate": "2021",
          "fuelType": "Petrol",
          "mileageFromOdometer": {"@type": "QuantitativeValue", "value": "34000"},
          "offers": {"@type": "Offer", "price": "210000"}
        }
        </script>
      </head>
      <body>1st Owner Manual Petrol ₹ 2.10 Lakh</body>
    </html>
    """
    res = analyze_listing_from_parts(
        url="https://www.cardekho.com/used-car-details/used-maruti-swift-pune/123456.htm",
        html=html,
        fetch_status="fetched_full",
    )
    assert res.platform_name == "CarDekho"
    assert res.brand == "Maruti Suzuki"
    assert res.model == "Swift"
    assert res.year == 2021
    assert res.asking_price_inr == 210000
    assert res.odometer_km == 34000
    assert res.city == "Pune"
    assert res.price_verdict == "suspiciously_low"
    assert "unusually low" in res.model_watchouts[0].lower()


def test_ssrf_blocks_localhost_and_private_ips():
    ok_local, _ = _is_safe_public_url("http://127.0.0.1:8000/admin")
    assert ok_local is False
    ok_priv, _ = _is_safe_public_url("http://192.168.1.10/router")
    assert ok_priv is False
    ok_scheme, _ = _is_safe_public_url("file:///etc/passwd")
    assert ok_scheme is False
    ok_pub, _ = _is_safe_public_url("https://www.marutisuzukitruevalue.com/buy-car/eeco-in-solapur-2019/b26020147230")
    assert ok_pub is True
