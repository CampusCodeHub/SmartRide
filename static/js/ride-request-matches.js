(() => {
    "use strict";

    const panel = document.getElementById("passenger-offer-matches");
    const list = document.getElementById("driver-offer-match-list");
    const status = document.getElementById("driver-offers-status");
    const refreshButton = document.getElementById("refresh-driver-offers");

    if (!panel || !list || !status || !refreshButton) return;

    const requestId = panel.dataset.requestId;
    const matchesUrl = panel.dataset.matchesUrl;
    const bookingUrl = panel.dataset.bookingUrl;

    let loading = false;
    let bookingSubmitted = false;

    function showStatus(message, type = "") {
        status.textContent = message;
        status.className = `request-matches-status ${type}`.trim();
    }

    async function getSessionToken() {
        if (!window.Clerk) {
            throw new Error("Clerk authentication is unavailable. Refresh the page and sign in again.");
        }

        await window.Clerk.load();

        if (!window.Clerk.session) {
            throw new Error("Please sign in to view compatible driver offers.");
        }

        const token = await window.Clerk.session.getToken();

        if (!token) {
            throw new Error("Your sign-in session could not be verified.");
        }

        return token;
    }

    async function apiRequest(url, method = "GET", body = null) {
        const token = await getSessionToken();

        const options = {
            method,
            headers: {
                Authorization: `Bearer ${token}`,
                Accept: "application/json"
            },
            credentials: "same-origin"
        };

        if (body !== null) {
            options.headers["Content-Type"] = "application/json";
            options.body = JSON.stringify(body);
        }

        const response = await fetch(url, options);
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(
                data.error || "SmartRide could not complete that request."
            );
        }

        return data;
    }

    function createElement(tag, className, text) {
        const node = document.createElement(tag);

        if (className) node.className = className;
        if (text !== undefined && text !== null) {
            node.textContent = String(text);
        }

        return node;
    }

    function formatDate(value) {
        if (!value) return "Date unavailable";

        const raw = String(value).slice(0, 10);
        const parsed = new Date(`${raw}T00:00:00`);

        if (Number.isNaN(parsed.getTime())) return raw;

        return new Intl.DateTimeFormat("en-GB", {
            day: "numeric",
            month: "short",
            year: "numeric"
        }).format(parsed);
    }

    function formatTime(value) {
        if (!value) return "Time unavailable";

        const match = String(value).match(/(\d{1,2}):(\d{2})/);

        if (!match) return String(value);

        return `${match[1].padStart(2, "0")}:${match[2]}`;
    }

    function formatMinutes(value) {
        const minutes = Number(value);

        return Number.isFinite(minutes)
            ? `${minutes.toFixed(1)} min`
            : "Not available";
    }

    function formatRating(value, reviewCount) {
        const count = Number(reviewCount || 0);
        const rating = Number(value || 0);
        if (!count || !Number.isFinite(rating)) return "New driver";
        const rounded = Math.max(0, Math.min(5, Math.round(rating)));
        return `${"★".repeat(rounded)}${"☆".repeat(5 - rounded)} ${rating.toFixed(1)}/5 (${count} reviews)`;
    }

    function addMetric(container, label, value) {
        const metric = createElement("div", "request-match-metric");
        metric.append(
            createElement("span", "", label),
            createElement("strong", "", value)
        );
        container.appendChild(metric);
    }

    function isBookable(match) {
        return (
            match.road_route_status === "accepted" &&
            match.road_route_verified === true &&
            match.detour_within_limit === true &&
            match.passenger_detour_within_limit === true
        );
    }

    function matchStatus(match) {
        if (isBookable(match)) {
            return {
                label: "Road-route verified",
                className: "verified"
            };
        }

        if (
            match.road_route_status === "rejected" ||
            match.status === "rejected_detour" ||
            match.status === "rejected_passenger_detour"
        ) {
            return {
                label: "Outside a detour limit",
                className: "rejected"
            };
        }

        return {
            label: "Route verification unavailable",
            className: ""
        };
    }

    function createMatchCard(match) {
        const card = createElement("article", "request-match-card");
        const top = createElement("div", "request-match-top");

        const driverName = match.driver_name || "SmartRide driver";
        const badge = matchStatus(match);
        const statusBadge = createElement(
            "span",
            `request-match-status ${badge.className}`.trim(),
            badge.label
        );

        top.append(
            createElement("h3", "", driverName),
            statusBadge
        );

        const driverMeta = createElement(
            "p",
            "request-match-driver-meta",
            match.driver_university || "Student driver"
        );

        const route = createElement(
            "p",
            "request-match-route",
            `${match.offer_origin_address || "Pickup unavailable"} → ` +
            `${match.offer_destination_address || "Destination unavailable"}`
        );

        const metrics = createElement("div", "request-match-metrics");

        addMetric(metrics, "Travel date", formatDate(match.offer_travel_date));
        addMetric(metrics, "Departure", formatTime(match.offer_departure_time));
        addMetric(metrics, "Driver status", match.driver_is_available ? "Available for requests" : "Not marked available");
        addMetric(metrics, "Driver rating", formatRating(match.driver_average_rating, match.driver_review_count));
        if (match.women_only) addMetric(metrics, "Ride preference", "Women-only opt-in");
        if (match.accessibility_supported) addMetric(metrics, "Accessibility", "Support offered");
        addMetric(
            metrics,
            "Seats available",
            Number.isFinite(Number(match.remaining_seats))
                ? String(match.remaining_seats)
                : "Not available"
        );
        addMetric(
            metrics,
            "Additional travel",
            formatMinutes(match.additional_travel_time_minutes)
        );
        addMetric(
            metrics,
            "Driver detour limit",
            `${match.maximum_detour_minutes ?? "Not set"} min`
        );
        addMetric(
            metrics,
            "Your detour limit",
            `${match.passenger_max_detour_minutes ?? "Not set"} min`
        );

        // Conservative illustration for this request plus the driver only.
        // A larger group selected by the driver can change the final per-seat share.
        let costEstimate = null;
        const estimatedTripCost = Number(match.estimated_total_cost);
        const requestedSeats = Math.max(1, Number(match.passenger_count) || 1);
        if (Number.isFinite(estimatedTripCost) && estimatedTripCost > 0) {
            const perSeatEstimate = Math.round(
                (estimatedTripCost / (requestedSeats + 1) + Number.EPSILON) * 100
            ) / 100;
            const groupEstimate = Math.round(
                (perSeatEstimate * requestedSeats + Number.EPSILON) * 100
            ) / 100;
            const formatter = new Intl.NumberFormat("en-GB", {
                style: "currency", currency: match.currency || "GBP"
            });
            costEstimate = createElement("section", "request-match-cost-estimate");
            const costLabel = createElement("span", "request-match-cost-label", "Indicative cost for your request");
            const costAmounts = createElement("div", "request-match-cost-amounts");
            const perSeat = createElement("div", "");
            perSeat.append(
                createElement("span", "", "Estimated per seat"),
                createElement("strong", "", formatter.format(perSeatEstimate))
            );
            const groupTotal = createElement("div", "");
            groupTotal.append(
                createElement("span", "", `Your group · ${requestedSeats} passenger seat${requestedSeats === 1 ? "" : "s"}`),
                createElement("strong", "", formatter.format(groupEstimate))
            );
            costAmounts.append(perSeat, groupTotal);
            costEstimate.append(
                costLabel,
                costAmounts,
                createElement("p", "", "Illustration assumes only your request and the driver are selected. A larger selected group can change the final share. The 5% prototype fee is deducted from the driver's net amount, not added to your contribution. No real payment is collected.")
            );
        }

        const explanation = createElement(
            "p",
            "request-match-explanation",
            match.explanation ||
                "Review the route and detour information before requesting a booking. Any cost shown is an illustration for your group plus the driver; a larger selected group can change the final share."
        );

        const actions = createElement("div", "request-match-actions");

        if (isBookable(match) && !bookingSubmitted) {
            const bookButton = createElement(
                "button",
                "request-book-button",
                "Request this ride"
            );

            bookButton.type = "button";
            bookButton.dataset.bookOfferId = String(match.offer_id);
            bookButton.dataset.driverName = driverName;
            actions.appendChild(bookButton);

        } else if (bookingSubmitted) {
            actions.appendChild(
                createElement(
                    "span",
                    "request-match-status",
                    "Booking request submitted"
                )
            );
        } else {
            actions.appendChild(
                createElement(
                    "span",
                    "request-match-status",
                    "Not available to book"
                )
            );
        }

        card.append(
            top,
            driverMeta,
            route,
            metrics,
            ...(costEstimate ? [costEstimate] : []),
            explanation,
            actions
        );

        return card;
    }

    function renderMatches(matches) {
        list.replaceChildren();

        if (!Array.isArray(matches) || matches.length === 0) {
            list.appendChild(
                createElement(
                    "div",
                    "dashboard-empty",
                    "No compatible driver offers were found for this request yet. Refresh later or review another travel time."
                )
            );
            return;
        }

        const fragment = document.createDocumentFragment();

        matches.forEach(match => {
            fragment.appendChild(createMatchCard(match));
        });

        list.appendChild(fragment);
    }

    async function loadMatches() {
        if (loading || bookingSubmitted) return;

        loading = true;
        refreshButton.disabled = true;
        refreshButton.textContent = "Checking offers...";
        list.replaceChildren();
        showStatus("Checking compatible driver offers and road detours...");

        try {
            const data = await apiRequest(matchesUrl);

            if (!Array.isArray(data.matches)) {
                throw new Error("SmartRide returned an unexpected matching response.");
            }

            renderMatches(data.matches);

            const verified = Number(data.verified_match_count || 0);
            const pending = Number(data.pending_verification_count || 0);

            showStatus(
                `${data.match_count || data.matches.length} offer(s) found · ` +
                `${verified} road-verified · ${pending} awaiting verification.`,
                "success"
            );

        } catch (error) {
            console.error("Passenger driver-offer matching failed:", error);
            list.replaceChildren();
            showStatus(error.message, "error");

        } finally {
            loading = false;
            refreshButton.disabled = false;
            refreshButton.textContent = "↻ Refresh offers";
        }
    }

    async function requestBooking(button) {
        if (bookingSubmitted || button.disabled) return;

        const offerId = button.dataset.bookOfferId;
        const driverName = button.dataset.driverName || "this driver";

        if (!offerId) {
            showStatus("The selected driver offer is invalid.", "error");
            return;
        }

        if (!window.confirm(
            `Send a booking request to ${driverName}? The booking is not confirmed until the driver accepts.`
        )) {
            return;
        }

        button.disabled = true;
        button.textContent = "Sending request...";
        showStatus("Rechecking the route and sending your booking request...");

        try {
            const data = await apiRequest(
                bookingUrl,
                "POST",
                { offer_id: Number(offerId) }
            );

            bookingSubmitted = true;

            list.querySelectorAll("[data-book-offer-id]").forEach(otherButton => {
                otherButton.disabled = true;
                otherButton.textContent = "Booking request submitted";
            });

            button.textContent = "Booking request submitted";
            renderMatchesWithSubmittedState();

            showStatus(
                data.message ||
                    "Your booking request has been sent. The driver must accept it before the journey is confirmed.",
                "success"
            );

        } catch (error) {
            console.error("Passenger booking request failed:", error);
            button.disabled = false;
            button.textContent = "Request this ride";
            showStatus(error.message, "error");
        }
    }

    function renderMatchesWithSubmittedState() {
        list.querySelectorAll(".request-book-button").forEach(button => {
            button.disabled = true;
            button.textContent = "Booking request submitted";
        });
    }

    list.addEventListener("click", event => {
        const button = event.target.closest("[data-book-offer-id]");

        if (!button) return;

        requestBooking(button);
    });

    refreshButton.addEventListener("click", loadMatches);

    document.addEventListener("DOMContentLoaded", loadMatches);
})();
