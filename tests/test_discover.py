from datetime import date
from unittest.mock import patch

import pytest

from flask import Flask, render_template

from services import discover


@pytest.fixture
def client():
    test_app = Flask(__name__, template_folder="../templates", static_folder="../static")
    test_app.config["TESTING"] = True
    test_app.register_blueprint(discover.discover_bp)
    test_app.add_url_rule("/", "home", lambda: "home")
    test_app.add_url_rule("/find-ride", "find_ride", lambda: "find")
    test_app.add_url_rule("/offer-ride", "offer_ride", lambda: "offer")
    test_app.add_url_rule("/dashboard", "dashboard", lambda: "dashboard")
    test_app.add_url_rule("/api/ride-requests/<int:request_id>/matches", "get_ride_request_matches", lambda request_id: "{}")
    test_app.add_url_rule("/api/ride-requests/<int:request_id>/book", "request_ride_booking", lambda request_id: "{}")
    test_app.add_url_rule(
        "/ride-requests/<int:request_id>/matches", "ride_request_match_page",
        lambda request_id: render_template("ride_request_matches.html", request_id=request_id),
    )
    with test_app.test_client() as test_client:
        yield test_client


def test_word_scores_duplicate_letters_correctly():
    assert discover._score_guess("civic", "cocoa") == ["correct", "absent", "present", "absent", "absent"]
    marks = discover._score_guess("apple", "allee")
    assert marks == ["correct", "present", "absent", "absent", "correct"]


def test_daily_puzzle_metadata_is_consistent(client):
    response = client.get("/api/discover/puzzle")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["length"] == 5
    assert payload["max_attempts"] == 6
    assert "answer" not in payload


def test_puzzle_rejects_bad_guess(client):
    response = client.post("/api/discover/puzzle/guess", json={"guess": "no", "date": date.today().isoformat()})
    assert response.status_code == 400


def test_puzzle_rejects_unknown_words(client):
    response = client.post("/api/discover/puzzle/guess", json={"guess": "zzzzz", "date": discover._utc_day().isoformat()})
    assert response.status_code == 400


def test_atlas_question_does_not_expose_answer(client):
    response = client.get("/api/discover/atlas")
    assert response.status_code == 200
    payload = response.get_json()
    assert len(payload["choices"]) == 4
    assert "answer" not in payload


def test_atlas_answer_returns_explanation(client):
    question = client.get("/api/discover/atlas").get_json()
    with patch.object(discover, "_daily_atlas", return_value={**discover._daily_atlas(), "id": question["id"]}):
        response = client.post("/api/discover/atlas/answer", json={"id": question["id"], "choice": 0})
    assert response.status_code == 200
    assert "explanation" in response.get_json()


def test_discover_page_loads(client):
    response = client.get("/discover")
    assert response.status_code == 200
    assert b"The five-letter word" in response.data
    assert b"Knowledge worth sharing" in response.data
    assert b"DESTINATION DISCOVERY" in response.data


def test_places_input_validation():
    with pytest.raises(ValueError):
        discover.find_nearby_places(" ")
    with pytest.raises(ValueError):
        discover.find_nearby_places("Edinburgh", radius_km=3)


def test_places_request_uses_documented_categories():
    categories = set(discover._PLACE_CATEGORIES.split(","))
    assert "entertainment.museum" in categories
    assert "tourism.attraction" in categories
    assert "leisure.park" in categories
    assert "catering.cafe" in categories
    assert "entertainment.culture" in categories
    assert "tourism.museum" not in categories
    assert "leisure.recreation_ground" not in categories


def test_places_api_response_is_sanitised():
    feature = {"properties": {"name": "National Museum", "formatted": "Chambers Street, Edinburgh", "lat": 55.94, "lon": -3.19, "distance": 800, "categories": ["entertainment.museum"]}}
    place = discover._clean_place(feature)
    assert place["name"] == "National Museum"
    assert place["category"] == "Museum"
    assert "apiKey" not in str(place)


def test_passenger_waiting_room_renders_and_carries_destination(client):
    response = client.get("/ride-requests/321/matches?destination=Edinburgh%20Napier%20University")
    assert response.status_code == 200
    assert b"Make the wait worthwhile" in response.data
    assert b"Edinburgh Napier University" in response.data
    assert b"data-discover-puzzle" in response.data
    assert b"data-place-form" in response.data



def test_nearby_places_uses_server_key_and_caches_results(monkeypatch):
    discover._PLACE_CACHE.clear()
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-secret-not-returned")
    monkeypatch.setattr(discover, "geocode_address", lambda destination, country_codes="gb": {
        "latitude": 55.95, "longitude": -3.19, "display_name": "Edinburgh, Scotland, UK"
    })
    class FakeResponse:
        status_code = 200
        ok = True
        def json(self):
            return {"features": [{"properties": {
                "name": "National Museum of Scotland", "formatted": "Chambers Street, Edinburgh",
                "lat": 55.947, "lon": -3.19, "distance": 620,
                "categories": ["entertainment.museum"]
            }}]}
    calls = []
    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()
    monkeypatch.setattr(discover.requests, "get", fake_get)
    first = discover.find_nearby_places("Edinburgh Napier University", radius_km=5)
    second = discover.find_nearby_places("Edinburgh Napier University", radius_km=5)
    assert first["places"][0]["name"] == "National Museum of Scotland"
    assert first["places"][0]["category"] == "Museum"
    assert second["cached"] is True
    assert len(calls) == 1
    assert calls[0][1]["params"]["apiKey"] == "test-secret-not-returned"
    assert calls[0][1]["params"]["categories"] == discover._PLACE_CATEGORIES
    assert "tourism.museum" not in calls[0][1]["params"]["categories"]
    assert "test-secret-not-returned" not in str(first)


def test_every_daily_answer_is_accepted_as_a_valid_guess():
    assert set(discover._ANSWERS).issubset(discover._GUESSES)
    assert len(discover._ANSWERS) >= 250
