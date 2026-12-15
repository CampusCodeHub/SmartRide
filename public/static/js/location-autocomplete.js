(() => {
    "use strict";

    const API_URL = "/api/location/autocomplete";
    const REVERSE_API_URL = "/api/location/reverse";
    const MIN_QUERY_LENGTH = 3;
    const DEBOUNCE_DELAY = 400;
    const MAX_RESULTS = 6;
    const MAX_CURRENT_LOCATION_ACCURACY_METRES = 1000;

    function formatLocation(properties) {
        if (properties.formatted) return properties.formatted;

        const parts = [];

        if (properties.name) parts.push(properties.name);
        if (properties.street && properties.housenumber) {
            parts.push(`${properties.housenumber} ${properties.street}`);
        } else if (properties.street) {
            parts.push(properties.street);
        }

        if (properties.city && !parts.includes(properties.city)) {
            parts.push(properties.city);
        } else if (properties.town && !parts.includes(properties.town)) {
            parts.push(properties.town);
        } else if (properties.village && !parts.includes(properties.village)) {
            parts.push(properties.village);
        }

        if (properties.postcode) parts.push(properties.postcode);
        if (properties.country) parts.push(properties.country);

        return [...new Set(parts)].join(", ");
    }

    function initialiseAutocomplete(input) {
        if (input.dataset.autocompleteReady === "true") return;
        input.dataset.autocompleteReady = "true";

        const wrapper = document.createElement("div");
        wrapper.className = "location-autocomplete-wrapper";

        const inputRow = document.createElement("div");
        inputRow.className = "location-input-row";

        input.parentNode.insertBefore(wrapper, input);
        wrapper.appendChild(inputRow);
        inputRow.appendChild(input);

        // Current-location is useful for a journey origin, but usually not
        // for a destination. Opt in explicitly with data-current-location="true".
        const allowCurrentLocation = input.dataset.currentLocation === "true";
        let currentLocationButton = null;
        let currentLocationStatus = null;
        let lastAutomaticallySelectedLocation = "";

        if (allowCurrentLocation) {
            currentLocationButton = document.createElement("button");
            currentLocationButton.type = "button";
            currentLocationButton.className = "use-current-location";
            currentLocationButton.setAttribute("aria-label", "Use my current location");
            currentLocationButton.innerHTML = '<span aria-hidden="true">⌖</span><span class="location-button-label">Use my location</span>';
            inputRow.appendChild(currentLocationButton);

            currentLocationStatus = document.createElement("div");
            currentLocationStatus.className = "location-current-status";
            currentLocationStatus.setAttribute("role", "status");
            currentLocationStatus.setAttribute("aria-live", "polite");
            wrapper.appendChild(currentLocationStatus);
        }

        const dropdown = document.createElement("div");
        dropdown.className = "location-suggestions";
        dropdown.setAttribute("role", "listbox");
        dropdown.setAttribute("aria-label", "Location suggestions");
        dropdown.hidden = true;

        wrapper.appendChild(dropdown);

        const listId = `location-list-${Math.random().toString(36).slice(2)}`;

        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false");
        input.setAttribute("aria-controls", listId);
        dropdown.id = listId;

        let debounceTimer;
        let abortController;
        let activeIndex = -1;
        let selectedValue = input.value.trim();

        function closeDropdown() {
            dropdown.hidden = true;
            dropdown.replaceChildren();
            input.setAttribute("aria-expanded", "false");
            input.removeAttribute("aria-activedescendant");
            activeIndex = -1;
        }

        function showMessage(message) {
            dropdown.replaceChildren();

            const item = document.createElement("div");
            item.className = "location-suggestion-message";
            item.textContent = message;

            dropdown.appendChild(item);
            dropdown.hidden = false;
            input.setAttribute("aria-expanded", "true");
        }

        function updateActiveOption() {
            const options = dropdown.querySelectorAll(
                '[role="option"]'
            );

            options.forEach((option, index) => {
                const active = index === activeIndex;

                option.classList.toggle("active", active);
                option.setAttribute(
                    "aria-selected",
                    String(active)
                );

                if (active) {
                    input.setAttribute(
                        "aria-activedescendant",
                        option.id
                    );

                    option.scrollIntoView({
                        block: "nearest"
                    });
                }
            });
        }

        function setLocationStatus(message, state = "info") {
            if (!currentLocationStatus) return;
            currentLocationStatus.textContent = message;
            currentLocationStatus.dataset.state = state;
        }

        function selectLocation(location, source = "manual") {
            input.value = location;
            selectedValue = location;

            if (source === "device") {
                input.dataset.locationSource = "device";
                lastAutomaticallySelectedLocation = location;
            } else {
                delete input.dataset.locationSource;
                lastAutomaticallySelectedLocation = "";
            }

            input.setCustomValidity("");
            input.dispatchEvent(
                new Event("change", { bubbles: true })
            );

            closeDropdown();
        }

        async function useCurrentLocation() {
            if (!navigator.geolocation) {
                setLocationStatus(
                    "This browser cannot provide device location. Search for your starting point below.",
                    "warning"
                );
                return;
            }

            currentLocationButton.disabled = true;
            setLocationStatus("Checking your device location…", "info");

            navigator.geolocation.getCurrentPosition(async position => {
                try {
                    const accuracy = Number(position.coords.accuracy);

                    // Do not turn a broad network estimate into a street address.
                    // Importantly, leave any previous/manual value untouched.
                    if (!Number.isFinite(accuracy) || accuracy <= 0 || accuracy > MAX_CURRENT_LOCATION_ACCURACY_METRES) {
                        const estimate = Number.isFinite(accuracy) && accuracy > 0
                            ? (accuracy >= 1000
                                ? `${(accuracy / 1000).toLocaleString("en-GB", { maximumFractionDigits: 1 })} km`
                                : `${Math.round(accuracy)} m`)
                            : "unknown";
                        setLocationStatus(
                            `Couldn't get an accurate device location (about ${estimate} uncertainty). Search for your starting point below.`,
                            "warning"
                        );
                        return;
                    }

                    const params = new URLSearchParams({
                        lat: String(position.coords.latitude),
                        lon: String(position.coords.longitude),
                        lang: "en"
                    });
                    const response = await fetch(
                        `${REVERSE_API_URL}?${params.toString()}`,
                        {
                            headers: { "Accept": "application/json" },
                            credentials: "same-origin"
                        }
                    );
                    if (!response.ok) throw new Error("Reverse geocoding failed.");

                    const data = await response.json();
                    const feature = (data.features || [])[0];
                    const properties = feature ? (feature.properties || {}) : {};
                    const countryCode = String(
                        properties.country_code || properties.countrycode || ""
                    ).toLowerCase();
                    const country = String(properties.country || "").toLowerCase();
                    if (
                        (countryCode && countryCode !== "gb") ||
                        (!countryCode && country && country !== "united kingdom" && country !== "uk")
                    ) {
                        throw new Error("The device location was outside the supported area.");
                    }
                    const label = formatLocation(properties);
                    if (!label) throw new Error("No readable address was found for your location.");

                    selectLocation(label, "device");
                    setLocationStatus(
                        `Device location added (about ${Math.round(accuracy)} m accuracy). Check the pickup point.`,
                        "success"
                    );
                } catch (error) {
                    console.error("Current location lookup:", error);
                    setLocationStatus(
                        "Couldn't convert your device location into an address. Search for your starting point below.",
                        "warning"
                    );
                } finally {
                    currentLocationButton.disabled = false;
                }
            }, error => {
                const messages = {
                    1: "Location permission was denied. Allow access or search for your starting point below.",
                    2: "Your device couldn't provide a location. Search for your starting point below.",
                    3: "Device location timed out. Try again or search for your starting point below."
                };
                setLocationStatus(
                    messages[error.code] || "Device location is unavailable. Search for your starting point below.",
                    "warning"
                );
                currentLocationButton.disabled = false;
            }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
        }

        if (currentLocationButton) {
            currentLocationButton.addEventListener("click", useCurrentLocation);
        }

        function renderSuggestions(features) {
            dropdown.replaceChildren();
            activeIndex = -1;

            const locations = features
    .filter(feature => {
        const country = (
            feature.properties?.country || ""
        ).toLowerCase();

        return country === "united kingdom";
    })
    .map(feature => ({
        label: formatLocation(feature.properties || {}),
        coordinates: feature.geometry?.coordinates
    }))
    .filter(location => location.label);

            if (!locations.length) {
                showMessage("No matching locations found.");
                return;
            }

            locations.forEach((location, index) => {
                const option = document.createElement("button");

                option.type = "button";
                option.className = "location-suggestion";
                option.setAttribute("role", "option");
                option.setAttribute("aria-selected", "false");
                option.id = `${listId}-option-${index}`;

                const icon = document.createElement("span");
                icon.className = "location-suggestion-icon";
                icon.setAttribute("aria-hidden", "true");
                icon.textContent = "⌖";

                const label = document.createElement("span");
                label.className = "location-suggestion-label";
                label.textContent = location.label;

                option.append(icon, label);

                option.addEventListener("pointerdown", event => {
                    event.preventDefault();
                    selectLocation(location.label, "manual");
                });

                dropdown.appendChild(option);
            });

            dropdown.hidden = false;
            input.setAttribute("aria-expanded", "true");
        }

        async function searchLocations(query) {
            if (abortController) {
                abortController.abort();
            }

            abortController = new AbortController();

            showMessage("Searching locations...");

            try {
                const params = new URLSearchParams({
                    q: query,
                    limit: String(MAX_RESULTS),
                    lang: "en"
                });

                const response = await fetch(
                    `${API_URL}?${params.toString()}`,
                    {
                        signal: abortController.signal,
                        headers: {
                            "Accept": "application/json"
                        },
                        credentials: "same-origin"
                    }
                );

                if (!response.ok) {
                    throw new Error("Location search failed.");
                }

                const data = await response.json();

                if (input.value.trim() !== query) return;

                renderSuggestions(data.features || []);

            } catch (error) {
                if (error.name === "AbortError") return;

                console.error("Location autocomplete:", error);
                showMessage("Unable to load suggestions. Try again.");
            }
        }

        input.addEventListener("input", () => {
            const query = input.value.trim();

            if (input.dataset.locationSource && query !== lastAutomaticallySelectedLocation) {
                delete input.dataset.locationSource;
                lastAutomaticallySelectedLocation = "";
            }
            selectedValue = "";

            input.setCustomValidity(
                query ? "Please select a location from the suggestions." : ""
            );

            clearTimeout(debounceTimer);

            if (abortController) {
                abortController.abort();
            }

            if (query.length < MIN_QUERY_LENGTH) {
                closeDropdown();
                return;
            }

            debounceTimer = setTimeout(() => {
                searchLocations(query);
            }, DEBOUNCE_DELAY);
        });

        input.addEventListener("keydown", event => {
            const options = dropdown.querySelectorAll(
                '[role="option"]'
            );

            if (dropdown.hidden || !options.length) {
                if (event.key === "Escape") closeDropdown();
                return;
            }

            if (event.key === "ArrowDown") {
                event.preventDefault();

                activeIndex = Math.min(
                    activeIndex + 1,
                    options.length - 1
                );

                updateActiveOption();
            }

            if (event.key === "ArrowUp") {
                event.preventDefault();

                activeIndex = Math.max(activeIndex - 1, 0);
                updateActiveOption();
            }

            if (event.key === "Enter" && activeIndex >= 0) {
                event.preventDefault();

                options[activeIndex].click();
            }

            if (event.key === "Escape") {
                closeDropdown();
            }
        });

        input.addEventListener("blur", () => {
            window.setTimeout(() => {
                closeDropdown();
            }, 150);
        });

        input.addEventListener("focus", () => {
            if (
                input.value.trim().length >= MIN_QUERY_LENGTH &&
                input.value.trim() !== selectedValue
            ) {
                input.dispatchEvent(new Event("input"));
            }
        });

        input.form?.addEventListener("submit", event => {
            if (
                input.value.trim() &&
                input.value.trim() !== selectedValue
            ) {
                event.preventDefault();
                input.setCustomValidity(
                    "Please select a location from the suggestions."
                );
                input.reportValidity();
                input.focus();
            }
        });
    }

    function initialise() {
        document
            .querySelectorAll(".location-autocomplete")
            .forEach(initialiseAutocomplete);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initialise);
    } else {
        initialise();
    }
})();