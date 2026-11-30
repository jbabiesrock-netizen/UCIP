"use strict";

const CATEGORY_LABELS = {
    WITHIN_CONFIGURED_CAPS: "WITHIN CONFIGURED CAPS",
    ABOVE_CONFIGURED_CAPS: "ABOVE CONFIGURED CAPS",
    UNCAPPED: "UNCAPPED",
    RESTRICTED_ACTIVITY: "RESTRICTED ACTIVITY",
    HISTORICAL_COMPARISON_ONLY: "HISTORICAL COMPARISON"
};

let currentReserves = [];
let currentSourceSnapshots = null;
let selectedReserveAddress = null;
let sortAscending = true;

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

function showError(message) {
    const element = document.getElementById("error-message");
    element.textContent = message;
    element.classList.add("visible");
}

function clearError() {
    const element = document.getElementById("error-message");
    element.textContent = "";
    element.classList.remove("visible");
}

function setText(id, value) {
    document.getElementById(id).textContent = value;
}

function formatTokenAmount(rawValue, decimals) {
    if (rawValue === null || rawValue === undefined) {
        return "Unavailable";
    }

    try {
        const raw = BigInt(rawValue);
        const places = Number(decimals);

        if (!Number.isInteger(places) || places < 0) {
            return "Unavailable";
        }

        const divisor = 10n ** BigInt(places);
        const whole = raw / divisor;
        const fraction = raw % divisor;

        if (places === 0) {
            return whole.toLocaleString("en-US");
        }

        const fractionText = fraction
            .toString()
            .padStart(places, "0")
            .replace(/0+$/, "");

        const wholeText = whole.toLocaleString("en-US");

        return fractionText
            ? `${wholeText}.${fractionText}`
            : wholeText;
    } catch {
        return "Unavailable";
    }
}

function formatBoolean(value) {
    if (value === true) return "Yes";
    if (value === false) return "No";
    return "Unknown";
}

function formatBasisPoints(value) {
    if (!Number.isFinite(Number(value))) {
        return "Unavailable";
    }

    return `${(Number(value) / 100).toFixed(2)}%`;
}

function detailRow(label, value) {
    return `
        <div class="detail-row">
            <span>${escapeHTML(label)}</span>
            <strong>${escapeHTML(value)}</strong>
        </div>
    `;
}
function formatTimestamp(value) {
    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
        return "Unavailable";
    }

    return date.toLocaleString();
}

function renderOverview(summary) {
    const categories = summary.categories;

    setText("total-reserves", summary.reserve_count);
    setText(
        "within-caps",
        categories.WITHIN_CONFIGURED_CAPS.count
    );
    setText(
        "above-caps",
        categories.ABOVE_CONFIGURED_CAPS.count
    );
    setText(
        "restricted-activity",
        categories.RESTRICTED_ACTIVITY.count
    );

    const sameBlock = summary.data_quality.all_datasets_same_block;
    const warning = document.getElementById("historical-warning");

    if (sameBlock === true) {
        warning.querySelector("h3").textContent =
            "Source-block alignment verified";

        document.getElementById("historical-message").textContent =
            "Configuration and utilization snapshots report the same block alignment.";
    } else {
        warning.querySelector("h3").textContent =
            "Historical comparison safeguard";

        document.getElementById("historical-message").textContent =
            "Configuration and utilization measurements come from different source blocks. They must not be interpreted as one simultaneous market state.";
    }
}

function renderCategories(categories) {
    const container = document.getElementById("category-grid");

    container.innerHTML = Object.entries(CATEGORY_LABELS).map(
        ([key, label]) => {
            const category = categories[key];

            return `
                <article class="category-card">
                    <strong>${escapeHTML(category.count)}</strong>
                    <span>${escapeHTML(label)}</span>
                </article>
            `;
        }
    ).join("");
}

function capacityPill(status) {
    const styles = {
        WITHIN_CONFIGURED_CAP: "good",
        ABOVE_CONFIGURED_CAP: "bad",
        UNCAPPED: "warning"
    };

    const labels = {
        WITHIN_CONFIGURED_CAP: "Within cap",
        ABOVE_CONFIGURED_CAP: "Above cap",
        UNCAPPED: "Uncapped"
    };

    const style = styles[status] || "neutral";
    const label = labels[status] || "Unknown";

    return `<span class="pill ${style}">${label}</span>`;
}

function permissionPill(allowed) {
    if (allowed === true) {
        return '<span class="pill good">Permitted</span>';
    }

    if (allowed === false) {
        return '<span class="pill warning">Restricted</span>';
    }

    return '<span class="pill neutral">Unknown</span>';
}

function getRemainingCapacity(reserve, type) {
    const capacity = reserve.capacity || {};

    const data = type === "supply"
        ? capacity.supply_capacity
        : capacity.borrow_capacity;

    if (!data || data.remaining_raw === null ||
        data.remaining_raw === undefined) {
        return null;
    }

    try {
        return BigInt(data.remaining_raw);
    } catch {
        return null;
    }
}

function compareCapacity(a, b, type) {
    const aValue = getRemainingCapacity(a, type);
    const bValue = getRemainingCapacity(b, type);

    if (aValue === null && bValue === null) return 0;
    if (aValue === null) return 1;
    if (bValue === null) return -1;

    if (aValue < bValue) return sortAscending ? -1 : 1;
    if (aValue > bValue) return sortAscending ? 1 : -1;

    return 0;
}

function renderReserves(reserves) {
    const search = document.getElementById("reserve-search");
    const query = search.value.trim().toLowerCase();

    
const filtered = reserves.filter(reserve =>
        reserve.symbol.toLowerCase().includes(query) ||
        reserve.address.toLowerCase().includes(query)
    );

    const sortMode = document.getElementById("reserve-sort").value;

    const sorted = [...filtered].sort((a, b) => {
        let result = 0;

        if (sortMode === "symbol") {
            result = a.symbol.localeCompare(b.symbol);
        } else if (sortMode === "supply_remaining") {
            result = compareCapacity(a, b, "supply");
        } else if (sortMode === "borrow_remaining") {
            result = compareCapacity(a, b, "borrow");
        } else if (sortMode === "supply_status") {
            const aStatus = a.supply_capacity_status || "UNKNOWN";
            const bStatus = b.supply_capacity_status || "UNKNOWN";

            result = aStatus.localeCompare(bStatus);
        } else if (sortMode === "borrow_status") {
            const aStatus = a.borrowing_capacity_status || "UNKNOWN";
            const bStatus = b.borrowing_capacity_status || "UNKNOWN";

            result = aStatus.localeCompare(bStatus);
        }

        if (sortMode !== "supply_remaining" &&
            sortMode !== "borrow_remaining") {
            result *= sortAscending ? 1 : -1;
        }

        if (result !== 0) return result;

        const symbolResult = a.symbol.localeCompare(b.symbol);

        return symbolResult !== 0
            ? symbolResult
            : a.address.localeCompare(b.address);
    });

    const body = document.getElementById("reserve-table-body");

    if (filtered.length === 0) {
        body.innerHTML = `
            <tr>
                <td colspan="6" class="empty-state">
                    No matching reserves found.
                </td>
            </tr>
        `;
        return;
    }

    body.innerHTML = sorted.map(reserve => `
        <tr class="${selectedReserveAddress === reserve.address ? "selected-reserve-row" : ""}">
            <td>
                <button
                    type="button"
                    class="reserve-select-button"
                    data-reserve-address="${escapeHTML(reserve.address)}"
                    aria-label="Inspect ${escapeHTML(reserve.symbol)} reserve"
                    aria-pressed="${selectedReserveAddress === reserve.address}"
                >
                    ${escapeHTML(reserve.symbol)}
                </button>         
                <span class="reserve-address">
                    ${escapeHTML(reserve.address)}
                </span>
            </td>
            <td>
                ${capacityPill(reserve.supply_capacity_status)}
            </td>
            <td>
                ${capacityPill(reserve.borrowing_capacity_status)}
            </td>
            <td>
                ${permissionPill(
                    reserve.new_supply_allowed_by_configuration
                )}
            </td>
            <td>
                ${permissionPill(
                    reserve.new_borrowing_allowed_by_configuration
                )}
            </td>
            <td>
                ${reserve.same_source_block === true
                    ? '<span class="pill good">Aligned</span>'
                    : '<span class="pill warning">Historical</span>'}
            </td>
        </tr>
    `).join("");
}

function renderReserveDetails(reserve, sourceSnapshots) {
    const panel = document.getElementById("reserve-detail-panel");
    const title = document.getElementById("detail-reserve-title");
    const content = document.getElementById("reserve-detail-content");

    if (!reserve) {
        panel.hidden = true;
        return;
    }

    const config = reserve.configuration || {};
    const capacity = reserve.capacity || {};
    const pressure = reserve.pressure || {};

    const supply = capacity.supply_capacity || {};
    const borrowing = capacity.borrow_capacity || {};

    const reserveStatus = config.reserve_status || {};
    const collateral = config.collateral || {};
    const debt = config.debt || {};
    const liquidation = config.liquidation || {};

    const supplyPressure = pressure.supply || {};
    const borrowPressure = pressure.borrowing || {};

    const configSource = sourceSnapshots?.configuration || {};
    const utilizationSource = sourceSnapshots?.utilization || {};

    const decimals = Number(capacity.decimals ?? config.decimals ?? 18);

    const tokenAmount = value =>
        formatTokenAmount(value, decimals);

    const capacityDetails = (label, data) => `
        <article class="detail-card">
            <h4>${escapeHTML(label)}</h4>
            ${detailRow("Measured balance", tokenAmount(data.balance_raw))}
            ${detailRow("Configured cap", 
data.configured_cap_whole_tokens?.toLocaleString("en-US") ?? "Unavailable")}
            ${detailRow("Remaining capacity", tokenAmount(data.remaining_raw))}
            ${detailRow("Classification", data.status || "Unknown")}
        </article>
    `;

    title.textContent = `${reserve.symbol} Reserve Details`;

    content.innerHTML = `
        <div class="detail-identity">
            <p><strong>Token address:</strong>
                ${escapeHTML(reserve.address)}
            </p>
            <p><strong>Token decimals:</strong>
                ${escapeHTML(decimals)}
            </p>
        </div>

        <h3 class="detail-section-title">Configuration</h3>

        <div class="detail-grid">
            <article class="detail-card">
                <h4>Reserve Status</h4>
                ${detailRow("Active", formatBoolean(reserveStatus.active))}
                ${detailRow("Frozen", formatBoolean(reserveStatus.frozen))}
                ${detailRow("Paused", formatBoolean(reserveStatus.paused))}
                ${detailRow("New supply", 
formatBoolean(config.new_supply?.allowed_by_configuration))}
                ${detailRow("New borrowing", 
formatBoolean(config.new_borrowing?.allowed_by_configuration))}
            </article>

            <article class="detail-card">
                <h4>Collateral Configuration</h4>
                ${detailRow("Configuration", collateral.configuration_status || 
"Unknown")}
                ${detailRow("Loan-to-value", 
formatBasisPoints(collateral.ltv_bps))}
                ${detailRow("Liquidation threshold", 
formatBasisPoints(collateral.liquidation_threshold_bps))}
                ${detailRow("Can support new borrowing", 
formatBoolean(collateral.can_support_new_borrowing))}
            </article>

            <article class="detail-card">
                <h4>Debt and Liquidation</h4>
                ${detailRow("Existing debt", debt.existing_debt || "Unknown")}
                ${detailRow("New debt enabled", 
formatBoolean(debt.borrowing_enabled_for_new_debt))}
                ${detailRow("Liquidation bonus", 
formatBasisPoints(liquidation.bonus_bps))}
                ${detailRow("Execution eligibility", 
liquidation.execution_eligibility || "Unknown")}
            </article>
        </div>

        <h3 class="detail-section-title">Capacity Measurements</h3>

        <div class="detail-grid">
            ${capacityDetails("Supply Capacity", supply)}
            ${capacityDetails("Borrowing Capacity", borrowing)}
        </div>

        <h3 class="detail-section-title">Pressure Assessment</h3>

        <div class="detail-grid">
            <article class="detail-card">
                <h4>Supply Assessment</h4>
                ${detailRow("Cap comparison", 
supplyPressure.configured_cap_comparison || "Unknown")}
                ${detailRow("New activity", supplyPressure.new_activity_assessment 
|| "Unknown")}
                ${detailRow("Same source block", 
formatBoolean(supplyPressure.same_source_block))}
                ${detailRow("Ranking eligible", 
formatBoolean(supplyPressure.ranking_eligible))}
            </article>

            <article class="detail-card">
                <h4>Borrowing Assessment</h4>
                ${detailRow("Cap comparison", 
borrowPressure.configured_cap_comparison || "Unknown")}
                ${detailRow("New activity", borrowPressure.new_activity_assessment 
|| "Unknown")}
                ${detailRow("Same source block", 
formatBoolean(borrowPressure.same_source_block))}
                ${detailRow("Ranking eligible", 
formatBoolean(borrowPressure.ranking_eligible))}
            </article>
        </div>

        <h3 class="detail-section-title">Source Provenance</h3>

        <div class="detail-grid">
            <article class="detail-card">
                <h4>Configuration Snapshot</h4>
                ${detailRow("Block", configSource.block_number ?? "Unavailable")}
                ${detailRow("File", configSource.file || "Unavailable")}
            </article>

            <article class="detail-card">
                <h4>Utilization Snapshot</h4>
                ${detailRow("Block", utilizationSource.block_number ?? 
"Unavailable")}
                ${detailRow("File", utilizationSource.file || "Unavailable")}
            </article>
        </div>

        <p class="historical-detail-warning">
            Historical comparison only: these snapshots use
            ${escapeHTML(configSource.block_number ?? "an unknown")}
            and
            ${escapeHTML(utilizationSource.block_number ?? "an unknown")}
            source blocks. They must not be treated as simultaneous
            market conditions.
        </p>

        <p class="table-note">
            ${escapeHTML(capacity.interpretation || "")}
            ${escapeHTML(pressure.interpretation || "")}
            Liquidation execution eligibility is not established by this report.
        </p>
    `;

    panel.hidden = false;
}

function renderSources(sourceSnapshots) {
    const container = document.getElementById("source-snapshots");

    const sources = [
        ["Configuration", sourceSnapshots.configuration],
        ["Utilization", sourceSnapshots.utilization]
    ];

    container.innerHTML = sources.map(([label, source]) => `
        <article class="source-card">
            <h3>${label} Snapshot</h3>
            <p><strong>File:</strong> ${escapeHTML(source.file)}</p>
            <p><strong>Block:</strong> ${escapeHTML(source.block_number)}</p>
            <p><strong>Block hash:</strong> ${escapeHTML(source.block_hash)}</p>
        </article>
    `).join("");
}

function renderSafety(safety) {
    const container = document.getElementById("safety-status");

    const checks = [
        ["Read-only mode", safety.read_only],
        ["Wallet used", safety.wallet_used],
        ["Private keys used", safety.private_keys_used],
        ["Network requests made", safety.network_requests_made],
        ["Transaction sent", safety.transaction_sent],
        [
            "Execution eligibility determined",
            safety.execution_eligibility_determined
        ]
    ];

    container.innerHTML = checks.map(([label, value]) => {
        const safe = label === "Read-only mode"
            ? value === true
            : value === false;

        return `
            <div class="safety-item">
                <span>${escapeHTML(label)}</span>
                <strong>${safe ? "VERIFIED" : "CHECK REQUIRED"}</strong>
            </div>
        `;
    }).join("");
}

async function refreshDashboard() {
    const button = document.getElementById("refresh-button");

    button.disabled = true;
    button.textContent = "Refreshing...";

    clearError();

    try {
        const response = await fetch("/api/report", {
            method: "GET",
            cache: "no-store",
            headers: {
                "Accept": "application/json"
            }
        });

        if (!response.ok) {
            throw new Error(
                `Dashboard API returned HTTP ${response.status}.`
            );
        }

        const payload = await response.json();
        const summary = payload.summary;

        if (
            !summary ||
            summary.report_type !==
                "polygon_aave_reserve_intelligence_summary"
        ) {
            throw new Error("Unexpected dashboard report format.");
        }

        currentReserves = summary.reserves;
        currentSourceSnapshots = summary.source_snapshots;

        renderOverview(summary);
        renderCategories(summary.categories);
        renderReserves(currentReserves);
        renderSources(summary.source_snapshots);
        renderSafety(summary.safety);

        setText(
            "last-updated",
            `Updated ${formatTimestamp(payload.generated_at)}`
        );

    } catch (error) {
        console.error("Dashboard refresh failed:", error);
        showError(
            "Unable to load reserve intelligence. Check the local server and snapshot files."
        );
    } finally {
        button.disabled = false;
        button.textContent = "Refresh Data";
    }
}

document
    .getElementById("refresh-button")
    .addEventListener("click", refreshDashboard);

document
    .getElementById("reserve-search")
    .addEventListener("input", () => {
        renderReserves(currentReserves);
    });

document
    .getElementById("reserve-sort")
    .addEventListener("change", () => {
        renderReserves(currentReserves);
    });

document
    .getElementById("reserve-sort-direction")
    .addEventListener("click", () => {
        sortAscending = !sortAscending;

        const button = document.getElementById(
            "reserve-sort-direction"
        );

        button.textContent = sortAscending
            ? "↑ Ascending"
            : "↓ Descending";

        button.setAttribute(
            "aria-label",
            sortAscending
                ? "Change sort direction to descending"
                : "Change sort direction to ascending"
        );

        renderReserves(currentReserves);
    });

document
    .getElementById("reserve-table-body")
    .addEventListener("click", event => {
        const button = event.target.closest(".reserve-select-button");

        if (!button) {
            return;
        }

        const address = button.dataset.reserveAddress;
        const reserve = currentReserves.find(
            item => item.address === address
        );

        if (!reserve) {
            return;
        }

        selectedReserveAddress = address;
        renderReserves(currentReserves);
        renderReserveDetails(reserve, currentSourceSnapshots);
    });

document
    .getElementById("close-detail-button")
    .addEventListener("click", () => {
        selectedReserveAddress = null;
        renderReserves(currentReserves);
        document.getElementById("reserve-detail-panel").hidden = true;        
    });

refreshDashboard();
