
from datetime import date, time

from services import matching_service


def sample_offer():
    return {
        "id": 1,
        "driver_id": 10,
        "origin_latitude": 55.9500,
        "origin_longitude": -3.2000,
        "destination_latitude": 55.9000,
        "destination_longitude": -3.1000,
        "travel_date": date(2026, 11, 15),
        "departure_time": time(9, 0),
        "available_seats": 3,
        "max_detour_minutes": 10,
        "status": "open",
    }


def sample_request():
    return {
        "id": 20,
        "passenger_id": 25,
        "origin_latitude": 55.9400,
        "origin_longitude": -3.1800,
        "destination_latitude": 55.9100,
        "destination_longitude": -3.1200,
        "travel_date": date(2026, 11, 15),
        "departure_time": time(9, 10),
        "passenger_count": 1,
        "max_detour_minutes": 10,
        "status": "open",
    }


def test_returns_empty_when_offer_does_not_exist(monkeypatch):
    monkeypatch.setattr(
        matching_service,
        "get_ride_offer_for_matching",
        lambda offer_id, driver_id: None,
    )

    def unexpected_request_lookup(**kwargs):
        raise AssertionError("Requests should not be retrieved.")

    monkeypatch.setattr(
        matching_service,
        "get_open_ride_requests_for_matching",
        unexpected_request_lookup,
    )

    result = matching_service.find_matches_for_offer(1, 10)

    assert result == []


def test_retrieves_offer_and_requests(monkeypatch):
    offer = sample_offer()
    requests = [sample_request()]
    calls = {}

    def fake_get_offer(offer_id, driver_id):
        calls["offer"] = (offer_id, driver_id)
        return offer

    def fake_get_requests(travel_date, exclude_passenger_id):
        calls["requests"] = (travel_date, exclude_passenger_id)
        return requests

    monkeypatch.setattr(
        matching_service,
        "get_ride_offer_for_matching",
        fake_get_offer,
    )

    monkeypatch.setattr(
        matching_service,
        "get_open_ride_requests_for_matching",
        fake_get_requests,
    )

    result = matching_service.find_matches_for_offer(1, 10)

    assert calls["offer"] == (1, 10)
    assert calls["requests"] == (date(2026, 11, 15), 10)
    assert len(result) == 1
    assert result[0]["request_id"] == 20


def test_passes_matching_settings(monkeypatch):
    monkeypatch.setattr(
        matching_service,
        "get_ride_offer_for_matching",
        lambda offer_id, driver_id: sample_offer(),
    )

    monkeypatch.setattr(
        matching_service,
        "get_open_ride_requests_for_matching",
        lambda **kwargs: [sample_request()],
    )

    result = matching_service.find_matches_for_offer(
        1,
        10,
        pickup_radius_km=3.0,
        dropoff_radius_km=3.0,
        departure_window_minutes=30,
    )

    assert len(result) == 1


def test_returns_empty_when_no_requests_exist(monkeypatch):
    monkeypatch.setattr(
        matching_service,
        "get_ride_offer_for_matching",
        lambda offer_id, driver_id: sample_offer(),
    )

    monkeypatch.setattr(
        matching_service,
        "get_open_ride_requests_for_matching",
        lambda **kwargs: [],
    )

    result = matching_service.find_matches_for_offer(1, 10)

    assert result == []


def passenger_offer():
    offer = sample_offer()
    offer.update({
        "origin_address": "Merchiston Campus",
        "destination_address": "Leith",
        "remaining_seats": 3,
        "reserved_seats": 0,
        "driver_name": "Test Driver",
        "driver_university": "Edinburgh Napier University",
    })
    return offer


def passenger_request(max_detour=10):
    request = sample_request()
    request.update({
        "origin_address": "Merchiston Campus",
        "destination_address": "Leith",
        "max_detour_minutes": max_detour,
    })
    return request


def test_passenger_offer_search_returns_road_verified_offer(monkeypatch):
    offer = passenger_offer()
    request = passenger_request(max_detour=10)

    monkeypatch.setattr(
        matching_service,
        "get_user_ride_request_for_matching",
        lambda ride_request_id, passenger_id: request,
    )
    monkeypatch.setattr(
        matching_service,
        "get_open_ride_offers_for_matching",
        lambda travel_date, exclude_driver_id: [offer],
    )

    def fake_verify(current_offer, matches):
        matches[0].update({
            "road_route_verified": True,
            "road_route_status": "accepted",
            "detour_within_limit": True,
            "additional_travel_time_minutes": 4.0,
            "maximum_detour_minutes": 10,
        })
        return matches

    monkeypatch.setattr(
        matching_service,
        "_verify_individual_matches",
        fake_verify,
    )

    result = matching_service.find_matching_offers_for_request(20, 25)

    assert result["match_count"] == 1
    assert result["verified_match_count"] == 1
    assert result["matches"][0]["offer_id"] == 1
    assert result["matches"][0]["passenger_detour_within_limit"] is True
    assert result["matches"][0]["passenger_max_detour_minutes"] == 10


def test_passenger_offer_search_rejects_offer_over_passenger_detour_limit(
    monkeypatch,
):
    offer = passenger_offer()
    request = passenger_request(max_detour=3)

    monkeypatch.setattr(
        matching_service,
        "get_user_ride_request_for_matching",
        lambda ride_request_id, passenger_id: request,
    )
    monkeypatch.setattr(
        matching_service,
        "get_open_ride_offers_for_matching",
        lambda travel_date, exclude_driver_id: [offer],
    )

    def fake_verify(current_offer, matches):
        matches[0].update({
            "road_route_verified": True,
            "road_route_status": "accepted",
            "detour_within_limit": True,
            "additional_travel_time_minutes": 4.0,
            "maximum_detour_minutes": 10,
        })
        return matches

    monkeypatch.setattr(
        matching_service,
        "_verify_individual_matches",
        fake_verify,
    )

    result = matching_service.find_matching_offers_for_request(20, 25)

    assert result["match_count"] == 1
    assert result["verified_match_count"] == 0
    assert result["matches"][0]["road_route_status"] == "rejected"
    assert result["matches"][0]["status"] == "rejected_passenger_detour"
    assert result["matches"][0]["detour_within_limit"] is True
    assert result["matches"][0]["passenger_detour_within_limit"] is False


def test_passenger_offer_search_can_skip_route_verification(monkeypatch):
    offer = passenger_offer()
    request = passenger_request()

    monkeypatch.setattr(
        matching_service,
        "get_user_ride_request_for_matching",
        lambda ride_request_id, passenger_id: request,
    )
    monkeypatch.setattr(
        matching_service,
        "get_open_ride_offers_for_matching",
        lambda travel_date, exclude_driver_id: [offer],
    )

    def unexpected_verification(*args, **kwargs):
        raise AssertionError("Road verification should not run.")

    monkeypatch.setattr(
        matching_service,
        "_verify_individual_matches",
        unexpected_verification,
    )

    result = matching_service.find_matching_offers_for_request(
        20,
        25,
        verify_road_routes=False,
    )

    assert result["verified_match_count"] == 0
    assert result["pending_verification_count"] == 1
    assert result["matches"][0]["road_route_status"] == "not_checked"
    assert result["matches"][0]["passenger_detour_within_limit"] is None


def test_women_only_preference_requires_both_sides_to_opt_in():
    offer = {"women_only": True, "accessibility_supported": False}
    request = {"women_only": False, "accessibility_required": False}

    assert matching_service._preferences_are_compatible(offer, request) is False

    request["women_only"] = True
    assert matching_service._preferences_are_compatible(offer, request) is True


def test_accessibility_requirement_excludes_unsupported_vehicle():
    offer = {"women_only": False, "accessibility_supported": False}
    request = {"women_only": False, "accessibility_required": True}

    assert matching_service._preferences_are_compatible(offer, request) is False

    offer["accessibility_supported"] = True
    assert matching_service._preferences_are_compatible(offer, request) is True


def test_detailed_accessibility_requires_every_declared_capability():
    offer = {
        "women_only": False,
        "accessibility_supported": True,
        "accessibility_capabilities": [
            "foldable_wheelchair_storage",
            "extra_boarding_time",
        ],
    }
    request = {
        "women_only": False,
        "accessibility_required": True,
        "accessibility_needs": [
            "foldable_wheelchair_storage",
            "extra_boarding_time",
        ],
    }

    assert matching_service._preferences_are_compatible(offer, request) is True

    offer["accessibility_capabilities"] = ["foldable_wheelchair_storage"]
    assert matching_service._preferences_are_compatible(offer, request) is False


def test_corrupt_accessibility_data_fails_closed():
    offer = {
        "accessibility_supported": True,
        "accessibility_capabilities": "not-json",
    }
    request = {
        "accessibility_required": True,
        "accessibility_needs": '["mobility_aid_storage"]',
    }
    assert matching_service._preferences_are_compatible(offer, request) is False


def test_default_preferences_do_not_exclude_standard_journeys():
    offer = {}
    request = {}

    assert matching_service._preferences_are_compatible(offer, request) is True
