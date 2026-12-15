(() => {
    "use strict";

    const dashboard = document.getElementById("matching-dashboard");

    if (!dashboard) return;

    const button = document.getElementById("find-matches-button");
    const status = document.getElementById("matching-status");
    const matchList = document.getElementById("match-list");
    const matchesUrl = dashboard.dataset.matchesUrl;

    let loading = false;
    let map = null;

    let costAdjustmentReady = false;
    let adjustmentSubmitting = false;

    // Keep each type of map content independently replaceable.
    let driverMarkerLayer = null;
    let driverRouteLayer = null;
    let passengerMarkerLayer = null;
    let groupRouteLayer = null;
    let groupStopMarkerLayer = null;

    const OSRM_URL = "https://router.project-osrm.org/route/v1/driving/";

    // ---------------------------------------------------------
    // General utilities
    // ---------------------------------------------------------

    function showStatus(message, type = "") {
        if (!status) return;

        status.textContent = message;
        status.className = `matching-status ${type}`.trim();
    }

    async function getSessionToken() {
        if (!window.Clerk) {
            throw new Error(
                "Clerk authentication is unavailable. Please refresh."
            );
        }

        await window.Clerk.load();

        if (!window.Clerk.session) {
            throw new Error(
                "Please sign in before viewing potential matches."
            );
        }

        const token = await window.Clerk.session.getToken();

        if (!token) {
            throw new Error(
                "Your session could not be verified. Please sign in again."
            );
        }

        return token;
    }

    function createDetail(label, value) {
        const container = document.createElement("div");
        container.className = "match-detail";

        const heading = document.createElement("span");
        heading.textContent = label;

        const detail = document.createElement("strong");
        detail.textContent = value;

        container.append(heading, detail);

        return container;
    }

    function formatDistance(value) {
        if (value === null || value === undefined || value === "") {
            return "Not available";
        }

        const distance = Number(value);

        return Number.isFinite(distance)
            ? `${distance.toFixed(2)} km`
            : "Not available";
    }

    function formatMinutes(value) {
        if (value === null || value === undefined || value === "") {
            return "Not available";
        }

        const minutes = Number(value);

        return Number.isFinite(minutes)
            ? `${minutes.toFixed(1)} min`
            : "Not available";
    }

    // Reject null, undefined, empty strings and non-numeric values.
    function validCoordinates(latitude, longitude) {
        const isValidNumber = value =>
            (
                typeof value === "number" ||
                (
                    typeof value === "string" &&
                    value.trim() !== ""
                )
            ) &&
            Number.isFinite(Number(value));

        if (!isValidNumber(latitude) || !isValidNumber(longitude)) {
            return false;
        }

        const lat = Number(latitude);
        const lng = Number(longitude);

        return (
            lat >= -90 &&
            lat <= 90 &&
            lng >= -180 &&
            lng <= 180
        );
    }

    function escapeHtml(value) {
        return String(value).replace(/[&<>"']/g, character => ({
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;"
        })[character]);
    }

    // ---------------------------------------------------------
    // Map layer management
    // ---------------------------------------------------------

    function removeLayer(layer) {
        if (map && layer && map.hasLayer(layer)) {
            map.removeLayer(layer);
        }
    }

    function clearMapLayers() {
        removeLayer(driverMarkerLayer);
        removeLayer(driverRouteLayer);
        removeLayer(passengerMarkerLayer);
        removeLayer(groupRouteLayer);
        removeLayer(groupStopMarkerLayer);

        driverMarkerLayer = null;
        driverRouteLayer = null;
        passengerMarkerLayer = null;
        groupRouteLayer = null;
        groupStopMarkerLayer = null;
    }

    function fitAllMapLayers() {
        if (!map || typeof L === "undefined") return;

        const layers = [];

        // Recursively collect actual Leaflet layers from groups.
        function collectLeafLayers(layer) {
            if (!layer) return;

            if (typeof layer.eachLayer === "function") {
                layer.eachLayer(child => {
                    collectLeafLayers(child);
                });

                return;
            }

            layers.push(layer);
        }

        [
            driverMarkerLayer,
            driverRouteLayer,
            passengerMarkerLayer,
            groupRouteLayer,
            groupStopMarkerLayer
        ].forEach(collectLeafLayers);

        if (layers.length === 0) return;

        const featureGroup = L.featureGroup(layers);
        const bounds = featureGroup.getBounds();

        if (bounds.isValid()) {
            map.fitBounds(bounds, {
                padding: [45, 45],
                maxZoom: 14
            });
        }
    }

    // ---------------------------------------------------------
    // Map marker icons
    // ---------------------------------------------------------

    function createLocationIcon(type) {
        const styles = {
            pickup: { colour: "#79ad39", letter: "P" },
            dropoff: { colour: "#2878c8", letter: "D" },
            origin: { colour: "#159b75", letter: "S" },
            destination: { colour: "#e47b39", letter: "E" }
        };

        const style = styles[type] || styles.pickup;

        return L.divIcon({
            className: "smartride-location-marker",
            html: `
                <div style="
                    width: 30px;
                    height: 30px;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    border-radius: 50% 50% 50% 0;
                    transform: rotate(-45deg);
                    background: ${style.colour};
                    border: 2px solid white;
                    box-shadow: 0 2px 7px rgba(0,0,0,0.3);
                    color: white;
                    font-weight: 800;
                    font-size: 12px;
                ">
                    <span style="transform: rotate(45deg);">
                        ${style.letter}
                    </span>
                </div>
            `,
            iconSize: [30, 30],
            iconAnchor: [15, 30],
            popupAnchor: [0, -30]
        });
    }

    function createNumberedStopIcon(number, action) {
        const colours = {
            driver_origin: "#159b75",
            pickup: "#79ad39",
            dropoff: "#2878c8",
            driver_destination: "#e47b39"
        };

        const colour = colours[action] || "#555";

        return L.divIcon({
            className: "smartride-group-stop-marker",
            html: `
                <div style="
                    width: 32px;
                    height: 32px;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    border-radius: 50%;
                    background: ${colour};
                    border: 3px solid white;
                    box-shadow: 0 2px 7px rgba(0,0,0,0.35);
                    color: white;
                    font-weight: 800;
                    font-size: 13px;
                ">${number}</div>
            `,
            iconSize: [32, 32],
            iconAnchor: [16, 16],
            popupAnchor: [0, -16]
        });
    }

    // ---------------------------------------------------------
    // Map initialisation
    // ---------------------------------------------------------

    function initialiseMap() {
        if (typeof L === "undefined") {
            console.error("Leaflet is unavailable.");
            return false;
        }

        const mapElement = document.getElementById("journey-map");

        if (!mapElement) {
            console.error("Journey map container was not found.");
            return false;
        }

        try {
            if (!map) {
                map = L.map(mapElement, {
                    scrollWheelZoom: false
                });

                window.smartRideMap = map;

                L.tileLayer(
                    "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
                    {
                        maxZoom: 19,
                        attribution:
                            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                    }
                ).addTo(map);
            }

            map.invalidateSize();

            return true;

        } catch (error) {
            console.error("Map initialisation failed:", error);
            return false;
        }
    }

    // ---------------------------------------------------------
    // OSRM road route retrieval
    // ---------------------------------------------------------

    async function getRoadRoute(coordinates) {
        if (!Array.isArray(coordinates) || coordinates.length < 2) {
            throw new Error("At least two route locations are required.");
        }

        // Leaflet uses [latitude, longitude].
        // OSRM expects longitude,latitude.
        const coordinateString = coordinates
            .map(point => `${point[1]},${point[0]}`)
            .join(";");

        const url =
            `${OSRM_URL}${coordinateString}` +
            "?overview=full&geometries=geojson&steps=false";

        const response = await fetch(url);

        if (!response.ok) {
            throw new Error("OSRM route request failed.");
        }

        const data = await response.json();

        if (
            data.code !== "Ok" ||
            !Array.isArray(data.routes) ||
            !data.routes.length
        ) {
            throw new Error("OSRM did not return a valid route.");
        }

        const route = data.routes[0];

        if (
            !route.geometry ||
            !Array.isArray(route.geometry.coordinates) ||
            route.geometry.coordinates.length < 2
        ) {
            throw new Error("The returned route geometry is invalid.");
        }

        return {
            coordinates: route.geometry.coordinates.map(
                coordinate => [coordinate[1], coordinate[0]]
            ),
            distanceKm: route.distance / 1000,
            durationMinutes: route.duration / 60
        };
    }

    // ---------------------------------------------------------
    // Driver journey
    // ---------------------------------------------------------

    async function initialiseJourneyMap(offer) {
        if (!initialiseMap()) return false;

        // Clear previous map results before validating the new offer.
        clearMapLayers();

        const routeSummary = document.getElementById(
            "journey-route-summary"
        );

        if (routeSummary) {
            routeSummary.textContent = "";
        }

        if (
            !offer ||
            !validCoordinates(
                offer.origin_latitude,
                offer.origin_longitude
            ) ||
            !validCoordinates(
                offer.destination_latitude,
                offer.destination_longitude
            )
        ) {
            console.error("Invalid driver journey coordinates.");

            if (routeSummary) {
                routeSummary.textContent =
                    "Driver journey route unavailable because the offer coordinates are invalid.";
            }

            return false;
        }

        const origin = [
            Number(offer.origin_latitude),
            Number(offer.origin_longitude)
        ];

        const destination = [
            Number(offer.destination_latitude),
            Number(offer.destination_longitude)
        ];

        driverMarkerLayer = L.layerGroup().addTo(map);

        L.marker(origin, {
            icon: createLocationIcon("origin")
        })
            .bindPopup(
                `<strong>Driver starting point</strong><br>${escapeHtml(
                    offer.origin || "Starting location"
                )}`
            )
            .addTo(driverMarkerLayer);

        L.marker(destination, {
            icon: createLocationIcon("destination")
        })
            .bindPopup(
                `<strong>Driver destination</strong><br>${escapeHtml(
                    offer.destination || "Destination"
                )}`
            )
            .addTo(driverMarkerLayer);

        // Show journey endpoints while the road route loads.
        map.fitBounds(
            L.latLngBounds([origin, destination]),
            { padding: [45, 45] }
        );

        try {
            const route = await getRoadRoute([origin, destination]);

            driverRouteLayer = L.polyline(route.coordinates, {
                color: "#159b75",
                weight: 6,
                opacity: 0.85,
                lineCap: "round",
                lineJoin: "round"
            }).addTo(map);

            if (routeSummary) {
                routeSummary.textContent =
                    `Driver road route: ${route.distanceKm.toFixed(1)} km · ` +
                    `Approximately ${Math.round(route.durationMinutes)} minutes`;
            }

        } catch (error) {
            console.warn("Driver road route unavailable:", error);

            // Approximate straight-line fallback.
            driverRouteLayer = L.polyline(
                [origin, destination],
                {
                    color: "#159b75",
                    weight: 4,
                    opacity: 0.75,
                    dashArray: "8, 10"
                }
            ).addTo(map);

            if (routeSummary) {
                routeSummary.textContent =
                    "Approximate straight-line driver route. Road routing is unavailable.";
            }
        }

        fitAllMapLayers();

        return true;
    }

    // ---------------------------------------------------------
    // Passenger pickup and drop-off markers
    // ---------------------------------------------------------

    function addPassengerMarkers(matches) {
        if (!map || typeof L === "undefined") return 0;

        removeLayer(passengerMarkerLayer);
        passengerMarkerLayer = L.layerGroup().addTo(map);

        let markerCount = 0;

        matches.forEach((match, index) => {
            const passengerNumber = index + 1;

            if (
                validCoordinates(
                    match.pickup_latitude,
                    match.pickup_longitude
                )
            ) {
                const pickup = [
                    Number(match.pickup_latitude),
                    Number(match.pickup_longitude)
                ];

                L.marker(pickup, {
                    icon: createLocationIcon("pickup")
                })
                    .bindPopup(`
                        <strong>Passenger ${passengerNumber}: Pickup</strong>
                        <br>
                        ${escapeHtml(
                            match.pickup_address || "Pickup location"
                        )}
                    `)
                    .addTo(passengerMarkerLayer);

                markerCount++;
            }

            if (
                validCoordinates(
                    match.dropoff_latitude,
                    match.dropoff_longitude
                )
            ) {
                const dropoff = [
                    Number(match.dropoff_latitude),
                    Number(match.dropoff_longitude)
                ];

                L.marker(dropoff, {
                    icon: createLocationIcon("dropoff")
                })
                    .bindPopup(`
                        <strong>Passenger ${passengerNumber}: Drop-off</strong>
                        <br>
                        ${escapeHtml(
                            match.dropoff_address || "Drop-off location"
                        )}
                    `)
                    .addTo(passengerMarkerLayer);

                markerCount++;
            }
        });

        console.log(
            `SmartRide: ${markerCount} passenger location markers added.`
        );

        fitAllMapLayers();

        return markerCount;
    }

    // ---------------------------------------------------------
    // Optimised group route
    // ---------------------------------------------------------

    function getStopActionLabel(action) {
        const labels = {
            driver_origin: "Driver starts",
            pickup: "Passenger pickup",
            dropoff: "Passenger drop-off",
            driver_destination: "Driver destination"
        };

        return labels[action] || "Route stop";
    }

    function getValidGroupStops(group) {
        if (!group || !Array.isArray(group.route_stops)) {
            return {
                stops: [],
                error:
                    "The backend did not provide an optimiser stop sequence."
            };
        }

        if (group.route_stops.length < 2) {
            return {
                stops: [],
                error:
                    "The optimiser returned fewer than two route stops."
            };
        }

        const stops = [];

        // Validate every stop.
        // Never silently skip an invalid stop because that would
        // produce an incomplete or misleading group route.
        for (
            let index = 0;
            index < group.route_stops.length;
            index++
        ) {
            const stop = group.route_stops[index];

            if (
                !stop ||
                !validCoordinates(stop.latitude, stop.longitude)
            ) {
                return {
                    stops: [],
                    error:
                        `Optimiser stop ${index + 1} has invalid coordinates.`
                };
            }

            stops.push({
                ...stop,
                coordinates: [
                    Number(stop.latitude),
                    Number(stop.longitude)
                ]
            });
        }

        return {
            stops,
            error: null
        };
    }

    function addGroupStopMarkers(stops) {
        removeLayer(groupStopMarkerLayer);

        groupStopMarkerLayer = L.layerGroup().addTo(map);

        stops.forEach((stop, index) => {
            const number = index + 1;
            const actionLabel = getStopActionLabel(stop.action);

            const passengerInformation =
                stop.passenger_count !== undefined &&
                stop.passenger_count !== null
                    ? `<br>Passengers: ${escapeHtml(stop.passenger_count)}`
                    : "";

            const requestInformation =
                stop.request_id !== undefined &&
                stop.request_id !== null
                    ? `<br>Request ID: ${escapeHtml(stop.request_id)}`
                    : "";

            L.marker(stop.coordinates, {
                icon: createNumberedStopIcon(number, stop.action),
                zIndexOffset: 1000 + index
            })
                .bindPopup(`
                    <strong>Stop ${number}: ${escapeHtml(actionLabel)}</strong>
                    <br>
                    ${escapeHtml(
                        stop.address || "Location coordinates available"
                    )}
                    ${passengerInformation}
                    ${requestInformation}
                `)
                .addTo(groupStopMarkerLayer);
        });
    }

    function appendGroupRouteNotice(notice) {
        const message = document.getElementById("group-message");

        if (!message) return;

        message.textContent =
            `${message.textContent.trim()} ${notice}`.trim();
    }

    async function drawOptimisedGroupRoute(group) {
        removeLayer(groupRouteLayer);
        removeLayer(groupStopMarkerLayer);

        groupRouteLayer = null;
        groupStopMarkerLayer = null;

        if (
            !map ||
            !group ||
            group.status !== "selected_group"
        ) {
            return;
        }

        const result = getValidGroupStops(group);

        if (result.error) {
            console.warn(
                "Optimised group route unavailable:",
                result.error
            );

            appendGroupRouteNotice(
                `Map note: ${result.error} No complete group route has been drawn.`
            );

            return;
        }

        const stops = result.stops;

        // Use the exact sequence returned by the backend optimiser.
        // Do not sort or independently reorder these coordinates.
        const orderedCoordinates = stops.map(
            stop => stop.coordinates
        );

        // Add numbered markers in the same backend-generated order.
        addGroupStopMarkers(stops);

        try {
            const route = await getRoadRoute(orderedCoordinates);

            groupRouteLayer = L.polyline(route.coordinates, {
                color: "#7447c8",
                weight: 7,
                opacity: 0.9,
                lineCap: "round",
                lineJoin: "round"
            }).addTo(map);

            console.log(
                "SmartRide optimised group road route:",
                `${route.distanceKm.toFixed(1)} km`,
                `${Math.round(route.durationMinutes)} minutes`
            );

        } catch (error) {
            console.warn(
                "Optimised group road route unavailable:",
                error
            );

            // Retain the exact backend stop order in the fallback.
            groupRouteLayer = L.polyline(
                orderedCoordinates,
                {
                    color: "#7447c8",
                    weight: 5,
                    opacity: 0.85,
                    dashArray: "10, 10",
                    lineCap: "round",
                    lineJoin: "round"
                }
            ).addTo(map);

            appendGroupRouteNotice(
                "Map note: OSRM road routing is unavailable. The dashed purple line is an approximate straight-line route through the optimiser's ordered stops, not a verified road route."
            );
        }

        fitAllMapLayers();
    }

    // ---------------------------------------------------------
    // Passenger match cards
    // ---------------------------------------------------------

    function getVerificationStatus(match) {
        switch (match.road_route_status) {
            case "accepted":
                return {
                    label: "Road verified",
                    className: "verified"
                };

            case "rejected":
                return {
                    label: "Detour exceeded",
                    className: "rejected"
                };

            case "unavailable":
                return {
                    label: "Verification pending",
                    className: "pending"
                };

            default:
                return {
                    label: "Potential match",
                    className: "potential"
                };
        }
    }

    function renderMatch(match, index) {
        const card = document.createElement("article");
        card.className = "match-card";

        const top = document.createElement("div");
        top.className = "match-card-top";

        const heading = document.createElement("h3");
        heading.textContent = `Potential passenger ${index + 1}`;

        const badge = document.createElement("span");
        const verification = getVerificationStatus(match);

        badge.className = `match-status ${verification.className}`;
        badge.textContent = verification.label;

        top.append(heading, badge);

        const details = document.createElement("div");
        details.className = "match-details";

        details.append(
            createDetail(
                "Passenger",
                match.passenger_name || "SmartRide student"
            ),
            createDetail(
                "Passenger rating",
                Number(match.passenger_review_count) > 0
                    ? `${"★".repeat(Math.max(0, Math.min(5, Math.round(Number(match.passenger_average_rating) || 0))))}${"☆".repeat(5 - Math.max(0, Math.min(5, Math.round(Number(match.passenger_average_rating) || 0))))} ${Number(match.passenger_average_rating).toFixed(1)}/5 (${match.passenger_review_count} reviews)`
                    : "New passenger"
            ),
            createDetail(
                "Passengers",
                String(match.passenger_count ?? "Not available")
            ),
            createDetail(
                "Pickup distance",
                formatDistance(match.pickup_distance_km)
            ),
            createDetail(
                "Drop-off distance",
                formatDistance(match.dropoff_distance_km)
            ),
            createDetail(
                "Departure difference",
                formatMinutes(match.departure_difference_minutes)
            )
        );

        // Display road-route calculations when verification succeeded.
        if (match.road_route_verified === true) {
            details.append(
                createDetail(
                    "Original journey",
                    formatMinutes(match.original_route_duration_minutes)
                ),
                createDetail(
                    "Shared journey",
                    formatMinutes(match.shared_route_duration_minutes)
                ),
                createDetail(
                    "Additional travel time",
                    formatMinutes(match.additional_travel_time_minutes)
                ),
                createDetail(
                    "Maximum extra time",
                    formatMinutes(match.maximum_detour_minutes)
                )
            );
        }

        const explanation = document.createElement("p");
        explanation.className = "match-explanation";
        explanation.textContent =
            match.explanation ||
            "This request passed the initial journey screening.";

        card.append(top, details, explanation);

        return card;
    }

    function updateMatchingSummary(data) {
        const accepted = data.verified_match_count ?? 0;
        const rejected = data.rejected_match_count ?? 0;
        const pending = data.pending_verification_count ?? 0;

        const summary = [];

        if (accepted > 0) {
            summary.push(`${accepted} road-verified`);
        }

        if (rejected > 0) {
            summary.push(`${rejected} rejected`);
        }

        if (pending > 0) {
            summary.push(`${pending} pending verification`);
        }

        return summary.length > 0
            ? summary.join(" · ")
            : "No road-verified matches yet.";
    }

    // ---------------------------------------------------------
    // Optimised passenger group information
    // ---------------------------------------------------------

    function renderOptimisedGroup(data) {
        const panel = document.getElementById("optimised-group-panel");
        const description = document.getElementById("group-description");
        const details = document.getElementById("group-details");
        const passengerList = document.getElementById("group-passenger-list");
        const message = document.getElementById("group-message");
        const stopList = document.getElementById("group-stop-list");

        if (
            !panel ||
            !description ||
            !details ||
            !passengerList ||
            !message ||
            !stopList
        ) {
            return;
        }

        panel.hidden = true;
        details.replaceChildren();
        passengerList.replaceChildren();
        stopList.replaceChildren();
        message.textContent = "";

        const group = data.selected_group;

        if (!group || group.status !== "selected_group") {
            const statusMessages = {
                no_verified_candidates:
                    "No passengers passed road-route verification, so a group could not be selected.",

                no_feasible_group:
                    "No combination of passengers currently fits the available seats and detour limits.",

                unavailable:
                    "Group optimisation is temporarily unavailable. Individual matching results are still shown.",

                not_run:
                    "Group optimisation has not been run for this search.",

                offer_not_found:
                    "The ride offer could not be found."
            };

            description.textContent =
                "No recommended group is available yet.";

            message.textContent =
                data.group_optimisation_message ||
                statusMessages[data.group_optimisation_status] ||
                "No suitable passenger group was selected for this journey.";

            panel.hidden = false;

            return;
        }

        const requestIds = Array.isArray(group.request_ids)
            ? group.request_ids
            : [];

        const matches = Array.isArray(data.matches)
            ? data.matches
            : [];

        const selectedMatches = requestIds
            .map(requestId =>
                matches.find(match =>
                    String(match.request_id) === String(requestId)
                )
            )
            .filter(Boolean);

        if (selectedMatches.length === 0) {
            description.textContent =
                "Group selection needs to be refreshed.";

            message.textContent =
                "The server returned a selected group, but its passenger requests could not be matched to the displayed results.";

            panel.hidden = false;

            return;
        }

        description.textContent =
            "Selected by evaluating feasible passenger combinations and pickup/drop-off sequences. The engine prioritises carrying the most passengers, then minimises additional driving time and shared journey duration while respecting seat capacity and every passenger's detour limit.";

        const groupDetails = [
            [
                "Ride requests",
                String(group.group_size ?? requestIds.length)
            ],
            [
                "Total passengers",
                String(group.passenger_count ?? "Not available")
            ],
            [
                "Original journey",
                formatMinutes(group.original_duration_minutes)
            ],
            [
                "Shared journey",
                formatMinutes(group.shared_duration_minutes)
            ],
            [
                "Additional travel time",
                formatMinutes(group.additional_travel_time_minutes)
            ],
            [
                "Driver detour allowance",
                formatMinutes(group.maximum_detour_minutes)
            ],
            [
                "Seat utilisation",
                `${group.passenger_count ?? "?"} / ${group.available_seats ?? "?"}`
            ],
            [
                "Passenger detour checks",
                group.passenger_detours_within_limits === true
                    ? "All within limits"
                    : "Not confirmed"
            ]
        ];

        groupDetails.forEach(([label, value]) => {
            details.appendChild(createDetail(label, value));
        });
                const detoursByRequest = new Map(
            (
                Array.isArray(group.passenger_detours)
                    ? group.passenger_detours
                    : []
            ).map(item => [String(item.request_id), item])
        );

        selectedMatches.forEach((match, index) => {
            const passenger = document.createElement("div");
            passenger.className = "group-passenger";

            const heading = document.createElement("strong");
            heading.textContent = `Passenger request ${index + 1}`;

            const information = document.createElement("p");

            information.textContent =
                `${match.passenger_count ?? "?"} passenger(s) · ` +
                `${match.pickup_address || "Pickup unavailable"} → ` +
                `${match.dropoff_address || "Drop-off unavailable"}`;

            passenger.append(heading, information);

            const detour = detoursByRequest.get(
                String(match.request_id)
            );

            if (detour) {
                const metrics = document.createElement("p");
                metrics.className = "group-passenger-metrics";

                metrics.textContent =
                    `Journey: ${formatMinutes(detour.original_duration_minutes)} · ` +
                    `Shared: ${formatMinutes(detour.shared_duration_minutes)} · ` +
                    `Extra: ${formatMinutes(detour.additional_travel_time_minutes)} ` +
                    `(limit ${formatMinutes(detour.maximum_detour_minutes)})`;

                passenger.appendChild(metrics);
            }

            passengerList.appendChild(passenger);
        });

        // Display the exact sequence supplied by the backend.
        const stops = Array.isArray(group.route_stops)
            ? group.route_stops
            : [];

        stops.forEach((stop, index) => {
            const item = document.createElement("li");
            const title = document.createElement("strong");
            const address = document.createElement("span");

            title.textContent =
                `${index + 1}. ${getStopActionLabel(stop.action)}`;

            address.textContent =
                stop.address || "Location coordinates available";

            item.append(title, address);
            stopList.appendChild(item);
        });

        if (stops.length === 0) {
            const item = document.createElement("li");
            item.textContent =
                "Stop sequence is not available for this result.";

            stopList.appendChild(item);
        }

        message.textContent =
            "This is an algorithmic recommendation only. No passenger bookings have been confirmed.";

        panel.hidden = false;
    }

    // ---------------------------------------------------------
    // Driver cost-sharing and simulated payment records
    // ---------------------------------------------------------

    function getCostSharingUrl() {
        // The matching URL is generated by Flask for this exact offer.
        // Reuse its offer ID rather than hard-coding or guessing an ID.
        const match = matchesUrl.match(/^(.*)\/matches(?:\?.*)?$/);
        return match ? `${match[1]}/cost-sharing` : null;
    }

    function getCostAdjustmentUrl() {
    const panel = document.getElementById("cost-adjustment-panel");

    return panel?.dataset.adjustmentsUrl || null;
}

    function resetCostSharingPanel() {
        const panel = document.getElementById("cost-sharing-panel");
        const summary = document.getElementById("cost-sharing-summary");
        const list = document.getElementById("cost-sharing-list");
        const message = document.getElementById("cost-sharing-message");

        if (panel) panel.hidden = true;
        if (summary) summary.replaceChildren();
        if (list) list.replaceChildren();
        if (message) message.textContent = "";
    }

    function formatMoney(value, currency = "GBP") {
        if (value === null || value === undefined || value === "") {
            return "Not available";
        }

        const amount = Number(value);
        if (!Number.isFinite(amount)) return "Not available";

        const safeCurrency = /^[A-Z]{3}$/.test(String(currency))
            ? String(currency)
            : "GBP";

        try {
            return new Intl.NumberFormat("en-GB", {
                style: "currency",
                currency: safeCurrency
            }).format(amount);
        } catch (error) {
            return `${amount.toFixed(2)} ${safeCurrency}`;
        }
    }

    function toMinorUnits(value) {
        const amount = Number(value);
        return Number.isFinite(amount) ? Math.round(amount * 100) : 0;
    }

    function getPaymentStatus(paymentStatus) {
        switch (paymentStatus) {
            case "paid_demo":
                return {
                    label: "Paid (demo)",
                    className: "paid"
                };

            case "failed_demo":
                return {
                    label: "Failed (demo)",
                    className: "failed"
                };

            case "pending":
            default:
                return {
                    label: "Pending passenger action",
                    className: ""
                };
        }
    }

    function createCostSummaryItem(label, value) {
        const item = document.createElement("div");
        item.className = "cost-summary-item";

        const heading = document.createElement("span");
        heading.textContent = label;

        const amount = document.createElement("strong");
        amount.textContent = value;

        item.append(heading, amount);
        return item;
    }

    function createCostPaymentDetail(label, value) {
        const item = document.createElement("div");
        item.className = "cost-payment-detail";

        const heading = document.createElement("span");
        heading.textContent = label;

        const detail = document.createElement("strong");
        detail.textContent = value;

        item.append(heading, detail);
        return item;
    }

    function renderCostSharing(data) {
        const panel = document.getElementById("cost-sharing-panel");
        const summary = document.getElementById("cost-sharing-summary");
        const list = document.getElementById("cost-sharing-list");
        const message = document.getElementById("cost-sharing-message");

        if (!panel || !summary || !list || !message) return;

        summary.replaceChildren();
        list.replaceChildren();
        panel.hidden = false;

        const payments = Array.isArray(data.payments)
            ? data.payments
            : [];

        if (payments.length === 0) {
            message.textContent =
                "No cost-sharing records were returned for the selected group.";
            return;
        }

        const currency = payments[0].currency || data.currency || "GBP";
        const estimatedTotal =
            data.estimated_total_cost ?? payments[0].estimated_total_cost;

        const totalPassengerContribution = payments.reduce(
            (total, payment) =>
                total + toMinorUnits(payment.gross_passenger_share),
            0
        );

        const totalServiceFee = payments.reduce(
            (total, payment) =>
                total + toMinorUnits(payment.service_fee_amount),
            0
        );

        const totalDriverNet = payments.reduce(
            (total, payment) =>
                total + toMinorUnits(payment.driver_net_amount),
            0
        );

        summary.style.gridTemplateColumns =
            "repeat(auto-fit, minmax(160px, 1fr))";

        summary.append(
            createCostSummaryItem(
                "Estimated journey cost",
                formatMoney(estimatedTotal, currency)
            ),
            createCostSummaryItem(
                "Passenger contributions",
                formatMoney(totalPassengerContribution / 100, currency)
            ),
            createCostSummaryItem(
                "Total service fee (5%)",
                formatMoney(totalServiceFee / 100, currency)
            ),
            createCostSummaryItem(
                "Driver net from passengers",
                formatMoney(totalDriverNet / 100, currency)
            )
        );

        payments.forEach((payment, index) => {
            const card = document.createElement("article");
            card.className = "cost-payment-card";

            const heading = document.createElement("div");
            heading.className = "cost-payment-heading";

            const passenger = document.createElement("strong");
            passenger.textContent =
                payment.passenger_name ||
                `Passenger request ${payment.ride_request_id || index + 1}`;

            const statusBadge = document.createElement("span");
            const statusInfo = getPaymentStatus(payment.payment_status);
            statusBadge.className =
                `cost-payment-status ${statusInfo.className}`.trim();
            statusBadge.textContent = statusInfo.label;

            heading.append(passenger, statusBadge);

            const details = document.createElement("div");
            details.className = "cost-payment-details";

            details.append(
                createCostPaymentDetail(
                    "Passenger seats",
                    String(payment.passenger_count ?? "Not available")
                ),
                createCostPaymentDetail(
                    "Passenger contribution",
                    formatMoney(payment.gross_passenger_share, currency)
                ),
                createCostPaymentDetail(
                    "Service fee (5%)",
                    formatMoney(payment.service_fee_amount, currency)
                ),
                createCostPaymentDetail(
                    "Driver net contribution",
                    formatMoney(payment.driver_net_amount, currency)
                )
            );

            card.append(heading, details);
            list.appendChild(card);
        });

        message.textContent =
            data.message ||
            "Cost-sharing records are ready. Passenger payment statuses are simulated only.";
    }

    async function prepareCostSharing(offer, selectedGroup) {
    const panel = document.getElementById("cost-sharing-panel");
    const message = document.getElementById("cost-sharing-message");

    if (!panel || !message) return;

    resetCostSharingPanel();

    if (!selectedGroup || selectedGroup.status !== "selected_group") {
        setCostAdjustmentAvailability(
            false,
            "No verified passenger group is available for an adjustment."
        );
        return;
    }

    panel.hidden = false;

    const estimatedCost = Number(offer?.estimated_total_cost);

    if (
        offer?.estimated_total_cost === null ||
        offer?.estimated_total_cost === undefined ||
        offer?.estimated_total_cost === "" ||
        !Number.isFinite(estimatedCost) ||
        estimatedCost <= 0
    ) {
        message.textContent =
            "A selected passenger group is available, but no estimated journey cost was saved with this ride offer.";

        setCostAdjustmentAvailability(
            false,
            "An estimated journey cost is required before reporting an adjustment.",
            "error"
        );

        return;
    }

    const endpoint = getCostSharingUrl();

    if (!endpoint) {
        message.textContent =
            "The cost-sharing endpoint could not be resolved. Refresh the page and try again.";

        setCostAdjustmentAvailability(
            false,
            "The cost-sharing endpoint is unavailable.",
            "error"
        );

        return;
    }

    message.textContent =
        "Preparing the cost breakdown for the selected, road-verified group...";

    try {
        const token = await getSessionToken();

        const response = await fetch(endpoint, {
            method: "POST",
            headers: {
                Authorization: `Bearer ${token}`,
                Accept: "application/json"
            },
            credentials: "same-origin"
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                data.error ||
                "Unable to prepare cost-sharing records for this group."
            );
        }

        renderCostSharing(data);

        if (
            Array.isArray(data.payments) &&
            data.payments.length > 0
        ) {
            setCostAdjustmentAvailability(
                true,
                "Cost-sharing records are ready. You can now report an unexpected additional journey cost."
            );
        } else {
            setCostAdjustmentAvailability(
                false,
                "No passenger cost-sharing records were prepared. Refresh matching before reporting an adjustment.",
                "error"
            );
        }

    } catch (error) {
        console.error("Cost-sharing preparation failed:", error);

        message.textContent =
            error.message ||
            "Unable to prepare the cost-sharing breakdown right now.";

        setCostAdjustmentAvailability(
            false,
            "Cost sharing could not be prepared. An adjustment cannot be reported yet.",
            "error"
        );
    }
}

    // ---------------------------------------------------------
    // Retrieve and display matching results
    // ---------------------------------------------------------

    // ---------------------------------------------------------
// Unexpected trip cost adjustments
// ---------------------------------------------------------

function setCostAdjustmentAvailability(ready, message, type = "") {
    costAdjustmentReady = Boolean(ready);

    const submitButton = document.getElementById(
        "submit-cost-adjustment-button"
    );

    const messageElement = document.getElementById(
        "cost-adjustment-message"
    );

    if (submitButton) {
        submitButton.disabled = !costAdjustmentReady || adjustmentSubmitting;
    }

    if (messageElement && message) {
        messageElement.textContent = message;
        messageElement.className =
            `adjustment-message ${type}`.trim();
    }
}


function getIncidentTypeLabel(type) {
    const labels = {
        traffic: "Unexpected traffic",
        accident: "Accident-related delay",
        road_closure: "Road closure",
        vehicle_issue: "Vehicle issue",
        other: "Other unforeseen expense"
    };

    return labels[type] || "Other incident";
}


function renderCostAdjustmentHistory(adjustments) {
    const list = document.getElementById(
        "cost-adjustment-history"
    );

    if (!list) return;

    list.replaceChildren();

    if (!Array.isArray(adjustments) || adjustments.length === 0) {
        const empty = document.createElement("p");

        empty.className = "adjustment-message";
        empty.textContent =
            "No unexpected trip cost adjustments have been reported for this offer.";

        list.appendChild(empty);
        return;
    }

    adjustments.forEach(adjustment => {
        const card = document.createElement("article");

        card.className = "adjustment-history-card";

        const heading = document.createElement("h5");

        heading.textContent =
            getIncidentTypeLabel(adjustment.incident_type);

        const description = document.createElement("p");

        description.textContent =
            adjustment.description || "No explanation provided.";

        const total = document.createElement("p");

        total.textContent =
            `Additional journey cost: ${
                formatMoney(
                    adjustment.additional_total_cost,
                    adjustment.currency || "GBP"
                )
            }`;

        const driverShare = document.createElement("p");

        driverShare.textContent =
            `Driver's own share: ${
                formatMoney(
                    adjustment.driver_share_amount,
                    adjustment.currency || "GBP"
                )
            }`;

        const passengerShare = document.createElement("p");

        passengerShare.textContent =
            `Total passenger contributions: ${
                formatMoney(
                    adjustment.passenger_share_total,
                    adjustment.currency || "GBP"
                )
            }`;

        const serviceFee = document.createElement("p");

        serviceFee.textContent =
            `Total service fee: ${
                formatMoney(
                    adjustment.total_service_fee_amount,
                    adjustment.currency || "GBP"
                )
            }`;

        const date = document.createElement("p");

        if (adjustment.created_at) {
            const parsedDate = new Date(adjustment.created_at);

            date.textContent = Number.isNaN(parsedDate.getTime())
                ? `Reported: ${adjustment.created_at}`
                : `Reported: ${parsedDate.toLocaleString("en-GB")}`;
        }

        card.append(
            heading,
            description,
            total,
            driverShare,
            passengerShare,
            serviceFee,
            date
        );

        const passengers = Array.isArray(adjustment.passengers)
            ? adjustment.passengers
            : [];

        if (passengers.length > 0) {
            const passengerHeading = document.createElement("p");

            passengerHeading.textContent = "Passenger breakdown";
            passengerHeading.style.fontWeight = "700";

            card.appendChild(passengerHeading);

            passengers.forEach(passenger => {
                const passengerRow = document.createElement("p");

                passengerRow.textContent =
                    `${passenger.passenger_name || "Passenger"} · ` +
                    `${passenger.passenger_count} seat(s) · ` +
                    `Contribution: ${formatMoney(
                        passenger.gross_passenger_share
                    )} · ` +
                    `Fee: ${formatMoney(
                        passenger.service_fee_amount
                    )} · ` +
                    `Driver net: ${formatMoney(
                        passenger.driver_net_amount
                    )}`;

                const status = document.createElement("span");

                const statusInfo = getPaymentStatus(
                    passenger.payment_status
                );

                status.className =
                    `adjustment-history-status ${statusInfo.className}`.trim();

                status.textContent = statusInfo.label;

                card.append(passengerRow, status);
            });
        }

        list.appendChild(card);
    });
}


async function loadCostAdjustmentHistory(existingToken = null) {
    const list = document.getElementById(
        "cost-adjustment-history"
    );

    const endpoint = getCostAdjustmentUrl();

    if (!list || !endpoint) return;

    list.textContent = "Loading adjustment history...";

    try {
        const token = existingToken || await getSessionToken();

        const response = await fetch(endpoint, {
            method: "GET",
            headers: {
                Authorization: `Bearer ${token}`,
                Accept: "application/json"
            },
            credentials: "same-origin"
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                data.error ||
                "Unable to retrieve adjustment history."
            );
        }

        renderCostAdjustmentHistory(data.adjustments || []);

    } catch (error) {
        console.error(
            "Cost adjustment history retrieval failed:",
            error
        );

        list.textContent =
            error.message ||
            "Unable to retrieve adjustment history right now.";
    }
}


async function submitCostAdjustment(event) {
    event.preventDefault();

    const form = document.getElementById(
        "cost-adjustment-form"
    );

    const submitButton = document.getElementById(
        "submit-cost-adjustment-button"
    );

    const endpoint = getCostAdjustmentUrl();

    if (!form || !submitButton) return;

    if (!costAdjustmentReady || adjustmentSubmitting) {
        setCostAdjustmentAvailability(
            false,
            "Prepare cost-sharing records for the selected passenger group before reporting an adjustment.",
            "error"
        );

        return;
    }

    if (!form.reportValidity()) return;

    if (!endpoint) {
        setCostAdjustmentAvailability(
            true,
            "The adjustment endpoint could not be resolved. Refresh the page and try again.",
            "error"
        );

        return;
    }

    const formData = new FormData(form);

    const incidentType = String(
        formData.get("incident_type") || ""
    );

    const description = String(
        formData.get("description") || ""
    ).trim();

    const additionalCost = String(
        formData.get("additional_total_cost") || ""
    ).trim();

    const numericCost = Number(additionalCost);

    if (
        !Number.isFinite(numericCost) ||
        numericCost <= 0
    ) {
        setCostAdjustmentAvailability(
            true,
            "Enter a valid additional journey cost greater than zero.",
            "error"
        );

        return;
    }

    if (!incidentType || !description) {
        setCostAdjustmentAvailability(
            true,
            "Complete the incident type and explanation.",
            "error"
        );

        return;
    }

    adjustmentSubmitting = true;
    submitButton.disabled = true;
    submitButton.textContent = "Recording adjustment...";

    setCostAdjustmentAvailability(
        true,
        "Verifying the selected group and calculating the additional contributions..."
    );

    try {
        const token = await getSessionToken();

        const response = await fetch(endpoint, {
            method: "POST",
            headers: {
                Authorization: `Bearer ${token}`,
                "Content-Type": "application/json",
                Accept: "application/json"
            },
            credentials: "same-origin",
            body: JSON.stringify({
                incident_type: incidentType,
                description: description,
                additional_total_cost: additionalCost
            })
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                data.error ||
                "Unable to record the unexpected trip cost."
            );
        }

        form.reset();

        setCostAdjustmentAvailability(
            true,
            data.message ||
            "Unexpected trip cost adjustment recorded successfully. No real payment was taken.",
            "success"
        );

        // Retrieve the updated adjustment history.
        await loadCostAdjustmentHistory(token);

    } catch (error) {
        console.error(
            "Unexpected trip cost adjustment failed:",
            error
        );

        setCostAdjustmentAvailability(
            true,
            error.message ||
            "Unable to record the adjustment right now.",
            "error"
        );

    } finally {
        adjustmentSubmitting = false;

        submitButton.disabled = !costAdjustmentReady;
        submitButton.textContent = "Report Additional Cost →";
    }
}

    async function loadMatches() {
        if (loading) return;

        loading = true;
        button.disabled = true;
        button.textContent = "Searching for passengers...";

        matchList.replaceChildren();
        resetCostSharingPanel();
        setCostAdjustmentAvailability(
    false,
    "Find passengers and prepare cost-sharing records before reporting an adjustment."
);

        const groupPanel = document.getElementById(
            "optimised-group-panel"
        );

        if (groupPanel) {
            groupPanel.hidden = true;
        }

        showStatus(
            "Checking compatible requests and verifying road detours..."
        );

        try {
            const token = await getSessionToken();

            const response = await fetch(matchesUrl, {
                method: "GET",
                headers: {
                    Authorization: `Bearer ${token}`,
                    Accept: "application/json"
                },
                credentials: "same-origin"
            });

            const data = await response.json().catch(() => ({}));

            if (!response.ok) {
                throw new Error(
                    data.error || "Unable to retrieve potential matches."
                );
            }

            if (!Array.isArray(data.matches)) {
                throw new Error(
                    "The server returned an unexpected matching response."
                );
            }

            // Draw the driver's journey first.
            const mapReady = await initialiseJourneyMap(data.offer);

            if (!mapReady) {
                console.warn(
                    "Driver journey map could not be initialised."
                );
            }

            // Render individual passenger match cards.
            const fragment = document.createDocumentFragment();

            data.matches.forEach((match, index) => {
                fragment.appendChild(renderMatch(match, index));
            });

            matchList.appendChild(fragment);

            // Render the backend's group optimisation result.
            renderOptimisedGroup(data);

            // Draw passenger locations independently.
            const markerCount = mapReady
                ? addPassengerMarkers(data.matches)
                : 0;

            // Draw the selected group route using backend stop order.
            if (mapReady) {
                await drawOptimisedGroupRoute(data.selected_group);
            }

            fitAllMapLayers();

            // Prepare simulated cost-sharing only for a backend-selected group.
            // The server re-runs road verification and validates the group again.
            await prepareCostSharing(data.offer, data.selected_group);

            // Handle searches with no individual passenger matches.
            if (data.matches.length === 0) {
                showStatus(
                    "No potential passengers were found for this offer yet. " +
                    (
                        mapReady
                            ? "Your journey map is displayed."
                            : "The journey map could not be loaded."
                    ),
                    "success"
                );

                return;
            }

            const summary = updateMatchingSummary(data);

            showStatus(
                `${data.match_count ?? data.matches.length} passenger request(s) found. ` +
                `${markerCount} passenger location marker(s) displayed. ${summary}`,
                "success"
            );

        } catch (error) {
            console.error("Matching request failed:", error);

            showStatus(
                error.message ||
                "Something went wrong while finding matches.",
                "error"
            );

        } finally {
            loading = false;
            button.disabled = false;
            button.textContent = "Refresh Potential Matches →";
        }
    }

    // ---------------------------------------------------------
    // Event listeners
    // ---------------------------------------------------------

    const adjustmentForm = document.getElementById(
    "cost-adjustment-form"
);

if (adjustmentForm) {
    adjustmentForm.addEventListener(
        "submit",
        submitCostAdjustment
    );
}

// Load the existing adjustment history for this ride offer.
loadCostAdjustmentHistory();

    if (button && matchList && matchesUrl) {
        button.addEventListener("click", loadMatches);
    } else {
        console.error(
            "SmartRide matching page is missing required elements or its matches URL."
        );
    }

})();