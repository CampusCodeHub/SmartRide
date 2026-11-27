(() => {
    "use strict";

    const API_URL = "https://photon.komoot.io/api/";
    const MIN_QUERY_LENGTH = 3;
    const DEBOUNCE_DELAY = 400;
    const MAX_RESULTS = 6;

    function formatLocation(properties) {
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

        input.parentNode.insertBefore(wrapper, input);
        wrapper.appendChild(input);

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

        function selectLocation(location) {
            input.value = location;
            selectedValue = location;

            input.setCustomValidity("");
            input.dispatchEvent(
                new Event("change", { bubbles: true })
            );

            closeDropdown();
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
                    selectLocation(location.label);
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
                        }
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