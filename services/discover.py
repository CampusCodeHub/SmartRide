"""SmartRide Discover: daily puzzles, knowledge cards and nearby places.

The games and editorial cards are served locally. Nearby-place discovery is an
explicit opt-in call to Geoapify Places API and reuses GEOAPIFY_API_KEY; no key
is sent to the browser.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import math
import os
import re
import threading
import time

import requests
from flask import Blueprint, current_app, jsonify, render_template, request

from services.geocoding import (
    GeocodingConfigurationError,
    GeocodingError,
    LocationNotFoundError,
    geocode_address,
)


discover_bp = Blueprint("discover", __name__)

# A curated, compact answer/guess bank keeps the daily game self-contained.
# The browser never receives the answer until the player solves the puzzle or
# uses all six attempts.
_ANSWERS = tuple("""atlas amber apple arise beach bloom brain brave bread brick chair charm chess cloud coast crane cream dance dream earth elbow fairy faith flame flora focus forest frame fresh ghost giant globe grace grape green guide habit heart honey hotel humor index ivory jazz?""".replace("jazz?", "jazzy" ).split())
_GUESSES = set("""about above actor acute adapt admit adobe adopt adult after again agent agile agree ahead aisle alarm album alert alien align alike alive allow alone along aloud alpha altar alter angel anger angle angry apart apple apply arena argue arise armor aroma array arrow aside asset audio avoid awake award aware awful bacon badge baker basic beach began begin begun being below bench berry birth black blade blame blank blast blend bless blind block blood board boast boost booth bound brain brand brave bread break breed brick brief bring broad broke brown brush build built bunch burst buyer cabin cable camel candy canoe canon cargo carry carve catch cause chain chair chalk chaos charm chart chase cheap check cheek chess chest chief child chill china chips choir chose chunk civil claim class clean clear clerk click climb clock close cloud coach coast coral couch could count court cover crack craft crane crash cream crime crisp cross crowd crown crude crush curve cycle daily dance dated dealt death debit decade delay delta dense depth devil diary digit diner dirty doubt draft drama dream dress drift drink drive earth eight elite empty enemy enjoy enter entry equal error essay event every exact exist extra faith false fancy fault feast fence field fifth fifty fight final first flame flash fleet flesh float flood floor flour focus force forty forum found frame frank fraud fresh front fruit funny giant given glass globe glory glove going grace grade grain grant grape graph grass great green greet grill gross group grown guard guess guest guide habit happy hard?""".split())
# Remove accidental invalid token(s) and make sure all entries are five ASCII letters.
_GUESSES = {w for w in _GUESSES if re.fullmatch(r"[a-z]{5}", w)}
_ANSWERS = tuple(w for w in _ANSWERS if re.fullmatch(r"[a-z]{5}", w)) or ("atlas", "orbit", "river")
_GUESSES.update(_ANSWERS)
_ANSWERS = _ANSWERS + tuple(sorted(_GUESSES.difference(_ANSWERS)))

_ATLAS_QUESTIONS = (
    {
        "id": "atlas-edinburgh",
        "prompt": "Which Scottish landmark is famous for its dramatic volcanic rock and views over the city?",
        "choices": ["Arthur's Seat", "Ben Nevis", "Loch Ness", "The Old Man of Storr"],
        "answer": 0,
        "explanation": "Arthur's Seat is an ancient volcanic hill in Holyrood Park, rising above central Edinburgh.",
    },
    {
        "id": "atlas-antarctica",
        "prompt": "Which continent has no permanent native human population?",
        "choices": ["Europe", "Antarctica", "South America", "Australia"],
        "answer": 1,
        "explanation": "Antarctica has research stations and temporary residents, but no permanent native population.",
    },
    {
        "id": "atlas-lines",
        "prompt": "The Prime Meridian (0° longitude) passes through which historic London area?",
        "choices": ["Greenwich", "Camden", "Kew", "Richmond"],
        "answer": 0,
        "explanation": "The Prime Meridian is marked at the Royal Observatory in Greenwich, London.",
    },
    {
        "id": "atlas-lakes",
        "prompt": "Which is the largest freshwater lake by surface area?",
        "choices": ["Lake Victoria", "Lake Superior", "Lake Baikal", "Lake Tanganyika"],
        "answer": 1,
        "explanation": "Lake Superior is the largest freshwater lake by surface area. Lake Baikal is the deepest and holds the greatest volume of fresh water.",
    },
    {
        "id": "atlas-time",
        "prompt": "Which country spans the greatest number of time zones when overseas territories are included?",
        "choices": ["Russia", "United States", "France", "China"],
        "answer": 2,
        "explanation": "France spans the most time zones when its overseas territories are counted.",
    },
)

_KNOWLEDGE = [
    {
        "id": "edinburgh-rock", "category": "geography", "category_label": "Geography",
        "title": "A city built around an ancient volcano", "subtitle": "Edinburgh's landscape is shaped by deep geological time.",
        "read_time": "3 min read", "icon": "◈",
        "body": [
            "Much of Edinburgh's dramatic skyline is tied to volcanic activity and glaciers. Castle Rock is the remnant of a hard volcanic plug, while the surrounding softer rock was worn away over immense spans of time.",
            "Arthur's Seat is the remains of a much larger volcanic system. The hill and nearby Salisbury Crags sit within Holyrood Park, creating a remarkably rugged landscape close to the city centre.",
            "The next time you cross Edinburgh, notice how streets, ridges and viewpoints follow the shape of the land rather than a flat grid. The geology is part of the city's character."
        ],
    },
    {
        "id": "deep-sea", "category": "science", "category_label": "Science",
        "title": "Life without sunlight", "subtitle": "Some deep-sea ecosystems run on chemistry, not photosynthesis.",
        "read_time": "4 min read", "icon": "◎",
        "body": [
            "At hydrothermal vents on the ocean floor, seawater moves through hot rock and emerges carrying dissolved chemicals. Microorganisms use chemical energy in a process called chemosynthesis.",
            "These microbes form the base of food webs that can include tube worms, mussels and crabs. The ecosystems show that sunlight is not the only possible starting point for life-supporting energy flows.",
            "Hydrothermal vents are also valuable natural laboratories for studying how life adapts to pressure, heat and unusual chemistry."
        ],
    },
    {
        "id": "octopus", "category": "nature", "category_label": "Nature",
        "title": "An octopus has three hearts", "subtitle": "A clever marine animal with a very unusual circulation system.",
        "read_time": "3 min read", "icon": "✳",
        "body": [
            "Two branchial hearts pump blood through the gills, while a systemic heart sends oxygenated blood around the body. The systemic heart temporarily stops beating while the octopus swims, one reason crawling is often less energetically demanding.",
            "Octopus blood is blue because it uses haemocyanin, a copper-containing oxygen-carrying protein. This works well in cold, low-oxygen marine environments.",
            "Octopuses also have a large nervous system, with many neurons located in their arms. Each arm can process sensory information and coordinate complex movement."
        ],
    },
    {
        "id": "printing", "category": "history", "category_label": "History",
        "title": "The printing press changed the speed of ideas", "subtitle": "A technology story about copying, access and knowledge.",
        "read_time": "4 min read", "icon": "▤",
        "body": [
            "Movable-type printing in fifteenth-century Europe made it possible to reproduce texts more quickly and consistently than copying each page by hand. Johannes Gutenberg's press was a major milestone in this transformation.",
            "Printed books did not instantly become cheap or universal, but printing helped ideas, scientific observations and arguments travel between communities on a new scale.",
            "The story is a reminder that technologies matter not only because of what they do, but because of who can access the information they distribute."
        ],
    },
    {
        "id": "internet", "category": "technology", "category_label": "Technology",
        "title": "The internet is a network of networks", "subtitle": "A short guide to the architecture behind everyday apps.",
        "read_time": "4 min read", "icon": "⌘",
        "body": [
            "The internet is not one central computer. It is a global system of interconnected networks that agree to exchange data using shared protocols, including the Internet Protocol.",
            "When an app sends information, data is divided into packets. Routers help forward those packets across networks, and the receiving system reassembles them. Different routes can be used as network conditions change.",
            "The web is one service that runs on the internet. Email, online games, voice calls and many other services also use the underlying network."
        ],
    },
    {
        "id": "space", "category": "science", "category_label": "Science",
        "title": "A day on Venus is longer than its year", "subtitle": "Planetary rotation can be stranger than it first appears.",
        "read_time": "3 min read", "icon": "☼",
        "body": [
            "Venus rotates very slowly on its axis. One rotation takes about 243 Earth days, while one orbit around the Sun takes about 225 Earth days.",
            "Venus also rotates in the opposite direction to most planets. From the planet's surface, the Sun would appear to rise in the west and set in the east, although its thick clouds make direct observation difficult.",
            "A 'day' can mean a rotation relative to the stars or the time between two sunrises. Astronomers distinguish these carefully when comparing planets."
        ],
    },
]



_KNOWLEDGE.extend([
    {
        "id": "pompeii", "category": "history", "category_label": "History",
        "title": "Pompeii is a snapshot, not a time capsule", "subtitle": "An ancient Roman city preserved beneath volcanic material.",
        "read_time": "4 min read", "icon": "⌂",
        "body": [
            "The eruption of Mount Vesuvius in AD 79 buried Pompeii under layers of volcanic material. Excavations have revealed streets, homes, shops, public buildings and everyday objects that offer unusually detailed evidence of Roman urban life.",
            "The remains are not a perfectly frozen scene: the site has changed through excavation, conservation, weather and the passage of time. Archaeologists continue to reinterpret the evidence as new methods become available.",
            "Pompeii is valuable because it connects large historical events with ordinary routines: food, work, public spaces, decoration and the organisation of a city."
        ],
    },
    {
        "id": "qr-code", "category": "technology", "category_label": "Technology",
        "title": "QR codes began in the automotive industry", "subtitle": "A practical tracking problem led to a familiar square pattern.",
        "read_time": "3 min read", "icon": "▦",
        "body": [
            "The QR code was developed in Japan in the 1990s by Denso Wave, initially to track components more efficiently during vehicle manufacturing. It was designed to hold more information and be read quickly from different angles than traditional barcodes.",
            "The name stands for 'Quick Response'. The pattern includes positioning markers that help a scanner detect its orientation, which is one reason it can be read when rotated.",
            "QR codes later spread into retail, transport, payments, event tickets and public information. A manufacturing tool became a general-purpose bridge between physical objects and digital information."
        ],
    },
    {
        "id": "tardigrades", "category": "nature", "category_label": "Nature",
        "title": "Tardigrades can pause their metabolism", "subtitle": "Tiny animals with an extraordinary survival strategy.",
        "read_time": "4 min read", "icon": "✧",
        "body": [
            "Tardigrades, sometimes called water bears, are microscopic animals found in environments ranging from moss to deep-sea sediments. Some species can enter a dry, dormant state called a tun when conditions become harsh.",
            "In this state, metabolism becomes extremely low and the animal can tolerate conditions that would be lethal while active. When water returns, some tardigrades can become active again.",
            "They are not indestructible, and survival depends on species, conditions and exposure. Their biology is useful to researchers studying stress tolerance and the limits of life."
        ],
    },
    {
        "id": "alexandria", "category": "history", "category_label": "History",
        "title": "The Library of Alexandria was more than a building", "subtitle": "An ancient centre for collecting, translating and studying texts.",
        "read_time": "4 min read", "icon": "▤",
        "body": [
            "The ancient Library of Alexandria was associated with the Mouseion, a scholarly institution in Hellenistic Egypt. It aimed to gather texts and support research, discussion and the study of different subjects.",
            "Its history is complex. Rather than one clearly documented moment when every scroll was destroyed, the institution's resources and influence changed over centuries through political upheaval, conflict and shifts in patronage.",
            "The library remains a symbol of the ambition to collect knowledge across languages and disciplines, as well as a reminder that knowledge institutions depend on sustained support and preservation."
        ],
    },
    {
        "id": "bioluminescence", "category": "science", "category_label": "Science",
        "title": "Some living things make their own light", "subtitle": "Bioluminescence is a chemical reaction with many uses in nature.",
        "read_time": "3 min read", "icon": "✦",
        "body": [
            "Bioluminescence is light produced by a living organism through a chemical reaction. It occurs in many marine organisms, as well as some fungi and insects such as fireflies.",
            "The light can help attract prey, communicate, confuse predators or provide camouflage. In the deep sea, where sunlight is scarce, bioluminescence is especially widespread.",
            "Scientists also use bioluminescent proteins and related systems as research tools, allowing biological processes to be observed through light signals."
        ],
    },
    {
        "id": "tristan", "category": "geography", "category_label": "Geography",
        "title": "A tiny community in the South Atlantic", "subtitle": "Tristan da Cunha is among the world's most remote inhabited places.",
        "read_time": "3 min read", "icon": "⌖",
        "body": [
            "Tristan da Cunha is a volcanic island in the South Atlantic and part of a British Overseas Territory. Its small settled community is separated by a vast distance from major continental population centres.",
            "The island's isolation shapes transport, supply, weather planning and daily life. Access is generally by sea, and journeys depend on conditions in the South Atlantic.",
            "Remote communities show how geography is not only about maps: distance can influence education, healthcare, trade, infrastructure and the way people stay connected."
        ],
    },
])

_FACTS = (
    {"title": "A desert doesn't have to be hot", "text": "Antarctica is the world's largest desert. Deserts are defined by very low precipitation, not by high temperatures."},
    {"title": "Octopus blood is blue", "text": "Octopuses use haemocyanin, a copper-containing oxygen carrier, which gives their blood a blue colour."},
    {"title": "Venus spins unusually slowly", "text": "One rotation of Venus takes about 243 Earth days, longer than its roughly 225-day orbit around the Sun."},
    {"title": "A city shaped by ice", "text": "Edinburgh's glacial landscape helped shape the ridges and valleys that influence the city's famous street layout."},
    {"title": "A lake with extraordinary depth", "text": "Lake Baikal in Siberia is the deepest lake on Earth and holds about one-fifth of the world's unfrozen surface fresh water."},
    {"title": "The Moon is moving away", "text": "The Moon is drifting away from Earth by an average of roughly 3.8 centimetres each year, measured using laser reflectors."},
)

# Categories are taken from Geoapify's documented Places API taxonomy.
# Keep the list explicit: one unsupported category can make the whole request fail.
_PLACE_CATEGORIES = (
    "tourism.attraction,entertainment.museum,leisure.park,"
    "catering.cafe,entertainment.culture"
)
_PLACE_CACHE = {}
_PLACE_CACHE_LOCK = threading.Lock()
_PLACE_CACHE_TTL = 6 * 60 * 60


def _utc_day():
    return datetime.now(timezone.utc).date()


def _daily_answer(day=None):
    day = day or _utc_day()
    index = (day - date(2026, 12, 10)).days % len(_ANSWERS)
    return _ANSWERS[index]


def _daily_atlas(day=None):
    day = day or _utc_day()
    index = (day - date(2026, 12, 10)).days % len(_ATLAS_QUESTIONS)
    return _ATLAS_QUESTIONS[index]


def _score_guess(answer, guess):
    marks = ["absent"] * 5
    remaining = {}
    for i, letter in enumerate(answer):
        if guess[i] == letter:
            marks[i] = "correct"
        else:
            remaining[letter] = remaining.get(letter, 0) + 1
    for i, letter in enumerate(guess):
        if marks[i] == "correct":
            continue
        if remaining.get(letter, 0) > 0:
            marks[i] = "present"
            remaining[letter] -= 1
    return marks


def _places_api_key():
    key = os.getenv("GEOAPIFY_API_KEY", "").strip()
    if not key or key.lower() in {"your_api_key", "your_geoapify_api_key"}:
        raise GeocodingConfigurationError("Geoapify is not configured.")
    return key


def _clean_place(feature):
    props = feature.get("properties") if isinstance(feature, dict) else None
    if not isinstance(props, dict):
        return None
    name = str(props.get("name") or props.get("address_line1") or "").strip()
    if not name:
        return None
    try:
        lat, lon = float(props.get("lat")), float(props.get("lon"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(lon) and -180 <= lon <= 180):
        return None
    categories = props.get("categories") or []
    if not isinstance(categories, list):
        categories = []
    category_label = "Interesting place"
    category_map = (
        ("entertainment.museum", "Museum"),
        ("tourism.attraction", "Landmark"),
        ("tourism.sights", "Landmark"),
        ("leisure.park", "Park or green space"),
        ("leisure.picnic", "Park or green space"),
        ("catering.cafe", "Café"),
        ("entertainment.culture", "Culture and arts"),
    )
    for prefix, label in category_map:
        if any(str(item).startswith(prefix) for item in categories):
            category_label = label
            break
    distance = props.get("distance")
    try:
        distance = max(0, int(float(distance))) if distance is not None else None
    except (TypeError, ValueError):
        distance = None
    return {
        "name": name,
        "category": category_label,
        "address": str(props.get("formatted") or props.get("address_line2") or "").strip(),
        "latitude": lat,
        "longitude": lon,
        "distance_metres": distance,
        "website": str(props.get("website") or "").strip(),
    }


def find_nearby_places(destination, radius_km=5):
    """Find up to 12 nearby student-friendly places around a destination."""
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("Enter a destination to explore.")
    destination = destination.strip()
    if len(destination) < 3 or len(destination) > 120:
        raise ValueError("Destination must be between 3 and 120 characters.")
    try:
        radius_km = int(radius_km)
    except (TypeError, ValueError):
        raise ValueError("Choose a radius of 2, 5 or 10 kilometres.") from None
    if radius_km not in {2, 5, 10}:
        raise ValueError("Choose a radius of 2, 5 or 10 kilometres.")

    key = (destination.casefold(), radius_km)
    now = time.monotonic()
    with _PLACE_CACHE_LOCK:
        entry = _PLACE_CACHE.get(key)
        if entry and now - entry[0] < _PLACE_CACHE_TTL:
            return {"destination": entry[1]["destination"], "places": [dict(x) for x in entry[1]["places"]], "cached": True}

    centre = geocode_address(destination, country_codes="gb")
    api_key = _places_api_key()
    params = {
        "categories": _PLACE_CATEGORIES,
        "filter": f"circle:{centre['longitude']},{centre['latitude']},{radius_km * 1000}",
        "bias": f"proximity:{centre['longitude']},{centre['latitude']}",
        "limit": 20,
        "lang": "en",
        "apiKey": api_key,
    }
    try:
        response = requests.get(
            "https://api.geoapify.com/v2/places",
            params=params,
            headers={"Accept": "application/json", "Accept-Language": "en-GB,en"},
            timeout=(3.05, 8),
        )
    except requests.exceptions.RequestException:
        # Never chain the exception because the URL can contain the API key.
        raise GeocodingError("Nearby place search is temporarily unavailable.") from None
    if response.status_code in (401, 403):
        raise GeocodingConfigurationError("Geoapify Places API rejected the configured key or project permissions.")
    if response.status_code == 429:
        raise GeocodingError("Nearby place search is busy. Please try again shortly.")
    if response.status_code >= 500:
        raise GeocodingError("Nearby place search is temporarily unavailable.")
    if not response.ok:
        raise GeocodingError("Nearby places could not be retrieved for that destination.")
    try:
        payload = response.json()
    except ValueError:
        raise GeocodingError("Nearby place search returned an unreadable response.") from None
    features = payload.get("features", []) if isinstance(payload, dict) else []
    if not isinstance(features, list):
        raise GeocodingError("Nearby place search returned an unexpected response.")
    places = []
    seen = set()
    for feature in features:
        cleaned = _clean_place(feature)
        if not cleaned:
            continue
        identity = (cleaned["name"].casefold(), round(cleaned["latitude"], 5), round(cleaned["longitude"], 5))
        if identity in seen:
            continue
        seen.add(identity)
        places.append(cleaned)
        if len(places) >= 12:
            break
    result = {"destination": centre["display_name"], "places": places, "cached": False}
    with _PLACE_CACHE_LOCK:
        if len(_PLACE_CACHE) > 100:
            _PLACE_CACHE.clear()
        _PLACE_CACHE[key] = (now, result)
    return {"destination": result["destination"], "places": [dict(x) for x in places], "cached": False}


@discover_bp.get("/api/discover/fact")
def fact_of_the_day():
    day = _utc_day()
    index = (day - date(2026, 12, 10)).days % len(_FACTS)
    return jsonify({"date": day.isoformat(), **_FACTS[index]})


@discover_bp.get("/discover")
def discover_home():
    return render_template(
        "discover.html",
        initial_destination=(request.args.get("destination", "") or "")[:120],
        knowledge_articles=_KNOWLEDGE,
    )


@discover_bp.get("/api/discover/puzzle")
def puzzle_metadata():
    day = _utc_day()
    return jsonify({"date": day.isoformat(), "length": 5, "max_attempts": 6, "title": "The daily word"})


@discover_bp.post("/api/discover/puzzle/guess")
def puzzle_guess():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "A JSON guess is required."}), 400
    guess = str(data.get("guess", "")).strip().lower()
    if not re.fullmatch(r"[a-z]{5}", guess):
        return jsonify({"error": "Enter a five-letter word using A–Z."}), 400
    if guess not in _GUESSES:
        return jsonify({"error": "That word isn't in today's compact word list. Try a common five-letter word."}), 400
    today = _utc_day()
    if data.get("date") != today.isoformat():
        return jsonify({"error": "Today's puzzle has changed. Start the new daily puzzle."}), 409
    answer = _daily_answer(today)
    marks = _score_guess(answer, guess)
    solved = guess == answer
    used = data.get("attempt", 1)
    try:
        used = int(used)
    except (TypeError, ValueError):
        used = 1
    used = min(6, max(1, used))
    finished = solved or used >= 6
    result = {"marks": marks, "solved": solved, "finished": finished, "attempts_left": max(0, 6-used)}
    if finished:
        result["answer"] = answer.upper()
    return jsonify(result)


@discover_bp.get("/api/discover/atlas")
def atlas_question():
    q = _daily_atlas()
    return jsonify({"id": q["id"], "prompt": q["prompt"], "choices": q["choices"]})


@discover_bp.post("/api/discover/atlas/answer")
def atlas_answer():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Choose an answer."}), 400
    q = _daily_atlas()
    if data.get("id") != q["id"]:
        return jsonify({"error": "Today's question has changed. Refresh to try the new challenge."}), 409
    try:
        choice = int(data.get("choice"))
    except (TypeError, ValueError):
        return jsonify({"error": "Choose one of the available answers."}), 400
    correct = choice == q["answer"]
    return jsonify({"correct": correct, "correct_choice": q["choices"][q["answer"]], "explanation": q["explanation"]})


@discover_bp.get("/api/discover/places")
def nearby_places():
    destination = request.args.get("destination", "")
    radius = request.args.get("radius", "5")
    try:
        result = find_nearby_places(destination, radius)
        return jsonify(result), 200
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except GeocodingConfigurationError:
        current_app.logger.warning("SmartRide destination discovery is not configured for Geoapify Places API.")
        return jsonify({"error": "Destination discovery is not enabled for this Geoapify project yet. The rest of SmartRide Discover is still available."}), 503
    except LocationNotFoundError:
        return jsonify({"error": "We couldn't identify that destination. Try a town, campus or full address."}), 404
    except GeocodingError as error:
        current_app.logger.warning("SmartRide destination discovery failed: %s", str(error))
        return jsonify({"error": str(error)}), 503
    except Exception:
        current_app.logger.exception("Unexpected SmartRide destination discovery failure.")
        return jsonify({"error": "Nearby places are unavailable right now. Please try again later."}), 500
