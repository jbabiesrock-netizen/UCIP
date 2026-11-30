"use strict";

const CATEGORY_LABELS = {
    WITHIN_CONFIGURED_CAPS: "WITHIN CONFIGURED CAPS",
    ABOVE_CONFIGURED_CAPS: "ABOVE CONFIGURED CAPS",
    UNCAPPED: "UNCAPPED",
    RESTRICTED_ACTIVITY: "RESTRICTED ACTIVITY",
    HISTORICAL_COMPARISON_ONLY: "HISTORICAL COMPARISON"
};

let currentReserves = [];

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

function renderReserves(reserves) {
    const search = document.getElementById("reserve-search");
    const query = search.value.trim().toLowerCase();

    const filtered = reserves.filter(reserve =>
        reserve.symbol.toLowerCase().includes(query) ||
        reserve.address.toLowerCase().includes(query)
    );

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

    body.innerHTML = filtered.map(reserve => `
        <tr>
            <td>
                <span class="reserve-symbol">
                    ${escapeHTML(reserve.symbol)}
                </span>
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

refreshDashboard();
