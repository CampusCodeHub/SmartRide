(() => {
  "use strict";
  const q = (root, selector) => root.querySelector(selector);
  const qa = (root, selector) => Array.from(root.querySelectorAll(selector));
  const setMessage = (node, text, tone = "") => {
    if (!node) return;
    node.textContent = text;
    node.classList.remove("error", "success");
    if (tone) node.classList.add(tone);
  };

  function initWordle(root) {
    const board = q(root, "[data-word-board]");
    const form = q(root, "[data-word-form]");
    const input = q(root, "[data-word-input]");
    const feedback = q(root, "[data-word-feedback]");
    if (!board || !form || !input || root.dataset.initialised === "true") return;
    root.dataset.initialised = "true";

    let puzzle = null;
    let guesses = [];
    let finished = false;
    let busy = false;
    let storageKey = "";
    const render = () => {
      board.replaceChildren();
      for (let row = 0; row < 6; row += 1) {
        const rowNode = document.createElement("div");
        rowNode.className = "discover-word-row";
        const entry = guesses[row];
        for (let col = 0; col < 5; col += 1) {
          const cell = document.createElement("div");
          cell.className = "discover-word-cell";
          cell.textContent = entry ? entry.guess[col].toUpperCase() : "";
          if (entry) cell.classList.add(entry.marks[col]);
          rowNode.appendChild(cell);
        }
        board.appendChild(rowNode);
      }
      input.disabled = finished || busy;
      form.querySelector("button[type=submit]").disabled = finished || busy;
    };
    const save = () => {
      if (!storageKey) return;
      try { localStorage.setItem(storageKey, JSON.stringify({ guesses, finished })); } catch (_) { /* storage may be disabled */ }
    };
    const restore = () => {
      try {
        const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
        if (saved && Array.isArray(saved.guesses) && saved.guesses.length <= 6) {
          guesses = saved.guesses.filter(item => item && /^[a-z]{5}$/.test(item.guess) && Array.isArray(item.marks) && item.marks.length === 5);
          finished = Boolean(saved.finished);
        }
      } catch (_) { guesses = []; finished = false; }
    };

    fetch("/api/discover/puzzle", { headers: { "Accept": "application/json" } })
      .then(response => { if (!response.ok) throw new Error("Daily puzzle is temporarily unavailable."); return response.json(); })
      .then(data => {
        puzzle = data;
        storageKey = `smartride-word-${data.date}`;
        const dateNode = document.querySelector("[data-discover-date]");
        if (dateNode) dateNode.textContent = new Date(`${data.date}T12:00:00Z`).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
        restore();
        render();
        if (finished) setMessage(feedback, "You've completed today's puzzle. Come back tomorrow for a new word.", "success");
        else setMessage(feedback, guesses.length ? `${guesses.length} of 6 guesses used. Pick up where you left off.` : "Your daily puzzle is ready. Good luck!");
      })
      .catch(error => setMessage(feedback, error.message || "Unable to load the puzzle.", "error"));

    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (!puzzle || busy || finished) return;
      const guess = input.value.trim().toLowerCase();
      if (!/^[a-z]{5}$/.test(guess)) { setMessage(feedback, "Enter exactly five letters.", "error"); input.focus(); return; }
      busy = true; render(); setMessage(feedback, "Checking your guess…");
      try {
        const response = await fetch("/api/discover/puzzle/guess", {
          method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ guess, date: puzzle.date, attempt: guesses.length + 1 })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "That guess couldn't be checked.");
        guesses.push({ guess, marks: data.marks });
        finished = Boolean(data.finished);
        input.value = "";
        save();
        render();
        if (data.solved) setMessage(feedback, `Excellent — ${data.answer} is correct! New word tomorrow.`, "success");
        else if (finished) setMessage(feedback, `Today's word was ${data.answer}. There's always tomorrow.`, "success");
        else setMessage(feedback, `${data.attempts_left} ${data.attempts_left === 1 ? "guess" : "guesses"} remaining. Keep going.`);
      } catch (error) {
        setMessage(feedback, error.message || "Unable to check that guess.", "error");
      } finally { busy = false; render(); if (!finished) input.focus(); }
    });
  }

  function initAtlas(root) {
    const questionNode = q(root, "[data-atlas-question]");
    const choicesNode = q(root, "[data-atlas-choices]");
    const feedback = q(root, "[data-atlas-feedback]");
    if (!questionNode || !choicesNode || root.dataset.initialised === "true") return;
    root.dataset.initialised = "true";
    let questionId = "";
    fetch("/api/discover/atlas", { headers: { "Accept": "application/json" } })
      .then(response => { if (!response.ok) throw new Error("Today's atlas question is unavailable."); return response.json(); })
      .then(data => {
        questionId = data.id;
        questionNode.textContent = data.prompt;
        choicesNode.replaceChildren();
        data.choices.forEach((choice, index) => {
          const button = document.createElement("button");
          button.type = "button"; button.className = "atlas-choice"; button.textContent = `${String.fromCharCode(65 + index)}. ${choice}`;
          button.addEventListener("click", async () => {
            if (button.disabled) return;
            choicesNode.querySelectorAll("button").forEach(item => { item.disabled = true; });
            try {
              const response = await fetch("/api/discover/atlas/answer", { method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json" }, body: JSON.stringify({ id: questionId, choice: index }) });
              const result = await response.json();
              if (!response.ok) throw new Error(result.error || "Unable to check that answer.");
              button.classList.add(result.correct ? "selected-correct" : "selected-wrong");
              setMessage(feedback, `${result.correct ? "Correct." : `Not quite — the answer is ${result.correct_choice}.`} ${result.explanation}`, result.correct ? "success" : "");
            } catch (error) { setMessage(feedback, error.message, "error"); choicesNode.querySelectorAll("button").forEach(item => { item.disabled = false; }); }
          });
          choicesNode.appendChild(button);
        });
      }).catch(error => { questionNode.textContent = error.message; });
  }

  function initKnowledge() {
    const cards = qa(document, "[data-knowledge-card]");
    qa(document, "[data-knowledge-filter]").forEach(button => {
      button.addEventListener("click", () => {
        qa(document, "[data-knowledge-filter]").forEach(item => item.classList.toggle("active", item === button));
        const selected = button.dataset.knowledgeFilter;
        cards.forEach(card => { card.hidden = selected !== "all" && card.dataset.category !== selected; });
      });
    });
    const dialog = q(document, "[data-article-dialog]");
    if (!dialog) return;
    qa(document, "[data-article-open]").forEach(button => button.addEventListener("click", () => {
      const card = button.closest("[data-knowledge-card]");
      const body = q(card, `[data-article-body="${CSS.escape(button.dataset.articleOpen)}"]`);
      if (!body) return;
      q(dialog, "[data-article-title]").textContent = q(card, "h3").textContent;
      q(dialog, "[data-article-content]").replaceChildren(...Array.from(body.children).map(node => node.cloneNode(true)));
      if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "open");
    }));
    q(dialog, "[data-article-close]")?.addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  }

  function initFact() {
    qa(document, "[data-fact-of-day]").forEach(root => {
      const title = q(root, "[data-fact-title]");
      const text = q(root, "[data-fact-text]");
      fetch("/api/discover/fact", { headers: { "Accept": "application/json" } })
        .then(response => { if (!response.ok) throw new Error("Today's fact is unavailable."); return response.json(); })
        .then(data => { title.textContent = data.title; text.textContent = data.text; })
        .catch(() => { title.textContent = "Curiosity never goes out of date."; text.textContent = "Open the Curiosity Cabinet for more short reads across geography, history, science, nature and technology."; });
    });
  }

  function initPlaces(form) {
    const destinationInput = q(form, "[data-place-destination]");
    const radiusInput = q(form, "[data-place-radius]");
    const root = form.closest(".discover-panel, .discover-waiting") || form.parentElement;
    const feedback = q(root, "[data-place-feedback]");
    const resultsNode = q(root, "[data-place-results]");
    const filters = q(root, "[data-place-filters]");
    let allPlaces = [];
    let activeFilter = "all";
    const renderPlaces = () => {
      resultsNode.replaceChildren();
      const places = activeFilter === "all" ? allPlaces : allPlaces.filter(place => place.category === activeFilter);
      if (!places.length) {
        const empty = document.createElement("div"); empty.className = "discover-place-empty";
        empty.textContent = allPlaces.length ? "No places in this category were found nearby." : "No nearby places were found for this search. Try a wider radius or another destination.";
        resultsNode.appendChild(empty); return;
      }
      places.forEach(place => {
        const card = document.createElement("article"); card.className = "discover-place-card";
        const details = document.createElement("div");
        const type = document.createElement("span"); type.className = "place-type"; type.textContent = place.category;
        const title = document.createElement("h4"); title.textContent = place.name;
        const address = document.createElement("p");
        const distance = place.distance_metres == null ? "" : `${place.distance_metres >= 1000 ? `${(place.distance_metres / 1000).toFixed(1)} km` : `${place.distance_metres} m`} from destination`;
        address.textContent = [place.address, distance].filter(Boolean).join(" · ") || "Location details not supplied";
        details.append(type, title, address);
        const link = document.createElement("a"); link.href = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${place.latitude},${place.longitude}`)}`; link.target = "_blank"; link.rel = "noopener noreferrer"; link.textContent = "View map ↗";
        card.append(details, link); resultsNode.appendChild(card);
      });
    };
    filters?.querySelectorAll("[data-place-filter]").forEach(button => button.addEventListener("click", () => {
      activeFilter = button.dataset.placeFilter;
      filters.querySelectorAll("button").forEach(item => item.classList.toggle("active", item === button));
      renderPlaces();
    }));
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const destination = destinationInput.value.trim();
      if (destination.length < 3) { setMessage(feedback, "Enter a destination with at least three characters.", "error"); destinationInput.focus(); return; }
      const button = q(form, "button[type=submit]");
      button.disabled = true; button.textContent = "Searching…";
      setMessage(feedback, "Looking for places nearby…"); resultsNode.replaceChildren();
      try {
        const params = new URLSearchParams({ destination, radius: radiusInput.value || "5" });
        const response = await fetch(`/api/discover/places?${params.toString()}`, { headers: { "Accept": "application/json" } });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Nearby places are unavailable.");
        allPlaces = Array.isArray(data.places) ? data.places : [];
        activeFilter = "all";
        if (filters) { filters.hidden = !allPlaces.length; filters.querySelectorAll("button").forEach(item => item.classList.toggle("active", item.dataset.placeFilter === "all")); }
        setMessage(feedback, `${allPlaces.length} nearby ${allPlaces.length === 1 ? "place" : "places"} around ${data.destination}${data.cached ? " · saved result" : ""}.` , "success");
        renderPlaces();
      } catch (error) { allPlaces = []; setMessage(feedback, error.message || "Unable to search nearby places.", "error"); }
      finally { button.disabled = false; button.textContent = form.classList.contains("discover-place-form-large") ? "Find places ↗" : "Explore places"; }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    qa(document, "[data-discover-puzzle]").forEach(initWordle);
    qa(document, "[data-atlas-challenge]").forEach(initAtlas);
    initKnowledge();
    initFact();
    qa(document, "[data-place-form]").forEach(initPlaces);
  });
})();
