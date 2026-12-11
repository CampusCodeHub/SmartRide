(() => {
    "use strict";

    const costInput = document.getElementById("estimated_total_cost");
    const seatsInput = document.getElementById("available_seats");
    const panel = document.querySelector("[data-cost-estimator]");
    if (!costInput || !seatsInput || !panel) return;

    const fields = {
        perSeat: panel.querySelector("[data-cost-per-seat]"),
        fee: panel.querySelector("[data-cost-fee]"),
        netSeat: panel.querySelector("[data-cost-net-seat]"),
        netTotal: panel.querySelector("[data-cost-net-total]"),
        remaining: panel.querySelector("[data-cost-remaining]"),
        note: panel.querySelector("[data-cost-driver-note]")
    };

    const money = new Intl.NumberFormat("en-GB", {
        style: "currency", currency: "GBP"
    });
    const roundMoney = value => Math.round((value + Number.EPSILON) * 100) / 100;

    function updateEstimate() {
        const total = Number(costInput.value);
        const seats = Number.parseInt(seatsInput.value, 10);

        if (!Number.isFinite(total) || total <= 0 || !Number.isInteger(seats) || seats < 1) {
            [fields.perSeat, fields.fee, fields.netSeat, fields.netTotal, fields.remaining]
                .forEach(field => { if (field) field.textContent = "—"; });
            if (fields.note) fields.note.textContent = "Enter a trip estimate to see an example. Your own seat is included in the equal split.";
            return;
        }

        const perSeat = roundMoney(total / (seats + 1));
        const feePerSeat = roundMoney(perSeat * 0.05);
        const netPerSeat = roundMoney(perSeat - feePerSeat);
        const totalNetRecovery = roundMoney(netPerSeat * seats);
        const remainingDriverCost = roundMoney(total - totalNetRecovery);

        fields.perSeat.textContent = money.format(perSeat);
        fields.fee.textContent = money.format(feePerSeat);
        fields.netSeat.textContent = money.format(netPerSeat);
        fields.netTotal.textContent = money.format(totalNetRecovery);
        fields.remaining.textContent = money.format(remainingDriverCost);
        fields.note.textContent = `If all ${seats} passenger seat${seats === 1 ? "" : "s"} are filled, your estimated remaining trip cost would be ${money.format(remainingDriverCost)} after the simulated passenger contributions and fee deduction.`;
    }

    costInput.addEventListener("input", updateEstimate);
    seatsInput.addEventListener("change", updateEstimate);
    updateEstimate();
})();
