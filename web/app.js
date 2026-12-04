(function () {
  "use strict";

  const state = {
    csrfToken: "",
    activeTab: "tab-overview",
    loadedTabs: new Set(),
  };

  function el(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeHttpUrl(raw) {
    try {
      const parsed = new URL(String(raw || "").trim());
      if (parsed.protocol === "http:" || parsed.protocol === "https:") {
        return parsed.href;
      }
    } catch (_e) {
      return null;
    }
    return null;
  }

  function announce(message) {
    const region = el("live-status");
    if (region) {
      region.textContent = message;
    }
  }

  function showAlert(message, type) {
    const banner = el("global-alert");
    if (!banner) return;
    banner.textContent = message;
    banner.className = "alert-banner " + (type === "ok" ? "alert-ok" : "alert-err");
    announce(message);
  }

  function clearAlert() {
    const banner = el("global-alert");
    if (banner) {
      banner.className = "alert-banner hidden";
      banner.textContent = "";
    }
  }

  function shortHash(val) {
    const text = String(val || "");
    if (text.length <= 18) return text;
    return text.slice(0, 10) + "..." + text.slice(-6);
  }

  function fmtEth(val, maxDecimals) {
    const num = Number(val);
    if (!Number.isFinite(num)) return String(val || "0");
    return num.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: maxDecimals == null ? 6 : maxDecimals,
    });
  }

  async function apiGet(path) {
    const resp = await fetch(path, {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error((data.error && data.error.message) || "HTTP " + resp.status);
    }
    return data;
  }

  async function apiPost(path, body) {
    if (!state.csrfToken) {
      await initSession();
    }
    const resp = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRF-Token": state.csrfToken,
      },
      body: JSON.stringify(body || {}),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error((data.error && data.error.message) || "HTTP " + resp.status);
    }
    return data;
  }

  function renderKpis(containerId, items) {
    const root = el(containerId);
    if (!root) return;
    root.innerHTML = items
      .map(
        (item) =>
          '<div class="kpi-card">' +
          '<div class="kpi-label">' + escapeHtml(item.label) + "</div>" +
          '<div class="kpi-value">' + escapeHtml(item.value) + "</div>" +
          "</div>"
      )
      .join("");
  }

  // ---- Theme management
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const btn = el("theme-toggle");
    if (btn) {
      const isDark = theme === "dark";
      btn.setAttribute("aria-pressed", String(isDark));
      btn.textContent = isDark ? "Switch to Light Theme" : "Switch to Dark Theme";
    }
    try {
      localStorage.setItem("ta-theme", theme);
    } catch (_e) {
      // ignore storage failure
    }
  }

  function initTheme() {
    let saved = "dark";
    try {
      const stored = localStorage.getItem("ta-theme");
      if (stored === "light" || stored === "dark") saved = stored;
    } catch (_e) {
      // ignore
    }
    applyTheme(saved);
    const btn = el("theme-toggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme");
        applyTheme(current === "dark" ? "light" : "dark");
      });
    }
  }

  // ---- Accessible Tablist
  function activateTab(tabButton, focusTab) {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    tabs.forEach((btn) => {
      const selected = btn === tabButton;
      btn.setAttribute("aria-selected", String(selected));
      btn.setAttribute("tabindex", selected ? "0" : "-1");
      const panelId = btn.getAttribute("aria-controls");
      const panel = panelId ? el(panelId) : null;
      if (panel) {
        panel.hidden = !selected;
      }
    });
    if (focusTab) {
      tabButton.focus();
    }
    state.activeTab = tabButton.id;
    onTabSelected(tabButton.id);
  }

  function initTabs() {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    tabs.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateTab(btn, false));
      btn.addEventListener("keydown", (event) => {
        let nextIndex = null;
        if (event.key === "ArrowRight") nextIndex = (idx + 1) % tabs.length;
        else if (event.key === "ArrowLeft") nextIndex = (idx - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") nextIndex = 0;
        else if (event.key === "End") nextIndex = tabs.length - 1;
        if (nextIndex !== null) {
          event.preventDefault();
          activateTab(tabs[nextIndex], true);
        }
      });
    });
  }

  function onTabSelected(tabId) {
    clearAlert();
    if (tabId === "tab-overview") loadStatus();
    else if (tabId === "tab-wallets") loadWallets();
    else if (tabId === "tab-transactions") loadTransactions(false);
    else if (tabId === "tab-graph") loadGraph();
    else if (tabId === "tab-analytics") loadAnalytics();
    else if (tabId === "tab-reports") loadReports();
    else if (tabId === "tab-identities") loadIdentities("");
    else if (tabId === "tab-security") loadSecurity();
  }

  // ---- Session & Status
  function setConnectionPill(connected, label) {
    const pill = el("connection-pill");
    if (!pill) return;
    pill.className = "status-pill " + (connected ? "status-ok" : "status-warn");
    pill.textContent = (connected ? "● Ganache Connected" : "▲ Ganache Offline") + (label ? " (" + label + ")" : "");
  }

  async function initSession() {
    const data = await apiGet("/api/session");
    state.csrfToken = data.csrf_token || "";
    setConnectionPill(Boolean(data.ganache_connected), data.ganache_connected ? data.rpc_url : "offline");
  }

  async function loadStatus() {
    try {
      const data = await apiGet("/api/status");
      clearAlert();
      setConnectionPill(true, "Chain " + data.chain_id);
      renderKpis("overview-kpis", [
        { label: "RPC Endpoint", value: data.url },
        { label: "Chain / Network ID", value: data.chain_id + " / " + data.network_id },
        { label: "Latest Block", value: String(data.latest_block) },
        { label: "Gas Price (wei)", value: data.gas_price_wei },
        { label: "Ganache Accounts", value: String(data.accounts.length) },
        {
          label: "Block Cache (Hits / Misses)",
          value: data.cache.cache_hits + " / " + data.cache.cache_misses,
        },
      ]);
      const tbody = el("overview-accounts-body");
      tbody.innerHTML = data.accounts
        .map(
          (a) =>
            "<tr>" +
            "<td><span class='badge badge-onchain'>" + escapeHtml(a.label) + "</span></td>" +
            "<td class='mono'>" + escapeHtml(a.address) + "</td>" +
            "<td>" + escapeHtml(fmtEth(a.balance_eth, 4)) + " ETH</td>" +
            "</tr>"
        )
        .join("");
      announce("Loaded blockchain status for chain " + data.chain_id);
    } catch (err) {
      setConnectionPill(false, "unreachable");
      renderKpis("overview-kpis", [
        { label: "Node Status", value: "Offline" },
        { label: "Expected RPC", value: "http://127.0.0.1:7545" },
      ]);
      el("overview-accounts-body").innerHTML =
        "<tr><td colspan='3' class='muted'>" + escapeHtml(err.message) + "</td></tr>";
      showAlert(err.message, "err");
    }
  }

  // ---- Wallets & Transfer
  async function loadWallets() {
    try {
      const data = await apiGet("/api/wallets");
      clearAlert();
      const tbody = el("wallets-table-body");
      tbody.innerHTML = data.wallets
        .map((w) => {
          const ident = w.identity
            ? "<br><small class='muted'>" + escapeHtml(w.identity.label || w.identity.organization || w.identity.verification_status) + "</small>"
            : "";
          return (
            "<tr>" +
            "<td><strong>" + escapeHtml(w.label) + "</strong>" + ident + "</td>" +
            "<td class='mono' title='" + escapeHtml(w.address) + "'>" + escapeHtml(shortHash(w.address)) + "</td>" +
            "<td>" + escapeHtml(fmtEth(w.balance, 4)) + " ETH</td>" +
            "<td>" + escapeHtml(w.in_count) + " / " + escapeHtml(fmtEth(w.received, 4)) + "</td>" +
            "<td>" + escapeHtml(w.out_count) + " / " + escapeHtml(fmtEth(w.sent, 4)) + "</td>" +
            "<td>" + escapeHtml(fmtEth(w.fees_paid, 8)) + "</td>" +
            "</tr>"
          );
        })
        .join("");
      announce("Wallet table updated.");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  async function submitTransfer(event) {
    event.preventDefault();
    const resultBox = el("transfer-result");
    try {
      const payload = {
        from: el("tx-from").value.trim(),
        to: el("tx-to").value.trim(),
        amount: el("tx-amount").value.trim(),
        confirm: el("tx-confirm").checked,
      };
      const data = await apiPost("/api/transfer", payload);
      const r = data.receipt;
      resultBox.classList.remove("hidden");
      resultBox.innerHTML =
        "<p><span class='badge badge-onchain'>✓ " + escapeHtml(r.provenance) + "</span> Transfer confirmed in block <strong>" +
        escapeHtml(r.block_number) + "</strong></p>" +
        "<p class='mono'>Hash: " + escapeHtml(r.tx_hash) + "</p>" +
        "<p>Amount: " + escapeHtml(r.amount_eth) + " ETH | Gas used: " + escapeHtml(r.gas_used) + "</p>" +
        "<p>Sender balance: " + escapeHtml(fmtEth(r.sender_balance_eth, 4)) + " ETH | Receiver balance: " +
        escapeHtml(fmtEth(r.receiver_balance_eth, 4)) + " ETH</p>";
      el("tx-confirm").checked = false;
      showAlert("Transfer succeeded: " + r.amount_eth + " ETH.", "ok");
      loadWallets();
    } catch (err) {
      resultBox.classList.remove("hidden");
      resultBox.innerHTML = "<p class='badge badge-err'>Transfer Failed</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  // ---- Transactions
  async function loadTransactions(forceRefresh) {
    try {
      const wallet = encodeURIComponent(el("tx-filter-wallet").value.trim());
      const status = encodeURIComponent(el("tx-filter-status").value);
      const refresh = forceRefresh ? "1" : "0";
      const data = await apiGet("/api/transactions?wallet=" + wallet + "&status=" + status + "&refresh=" + refresh);
      clearAlert();
      el("tx-meta").textContent =
        "Showing " + data.transactions.length + " of " + data.total + " transaction(s) | " +
        "Cached blocks: " + data.cache.cached_blocks + " (hits: " + data.cache.cache_hits + ", misses: " + data.cache.cache_misses + ")";
      const tbody = el("tx-table-body");
      if (!data.transactions.length) {
        tbody.innerHTML = "<tr><td colspan='8' class='muted'>No matching transactions found.</td></tr>";
        return;
      }
      tbody.innerHTML = data.transactions
        .map((t) => {
          const statusBadge =
            t.status === 1
              ? "<span class='badge badge-onchain'>SUCCESS</span>"
              : "<span class='badge badge-err'>FAILED</span>";
          return (
            "<tr>" +
            "<td>" + escapeHtml(t.block) + " / " + escapeHtml(t.index) + "</td>" +
            "<td class='mono' title='" + escapeHtml(t.hash) + "'>" + escapeHtml(shortHash(t.hash)) + "</td>" +
            "<td>" + escapeHtml(t.from_label) + "<br><span class='mono muted'>" + escapeHtml(shortHash(t.from)) + "</span></td>" +
            "<td>" + escapeHtml(t.to_label) + "<br><span class='mono muted'>" + escapeHtml(shortHash(t.to || "")) + "</span></td>" +
            "<td>" + escapeHtml(fmtEth(t.value, 6)) + "</td>" +
            "<td>" + escapeHtml(fmtEth(t.fee, 8)) + "</td>" +
            "<td>" + statusBadge + "</td>" +
            "<td>" + escapeHtml(t.time) + "</td>" +
            "</tr>"
          );
        })
        .join("");
      announce("Loaded " + data.transactions.length + " transactions.");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- Fund Flow
  function renderFlowTreeHtml(node, mode) {
    if (!node.edges || !node.edges.length) return "";
    const arrow = mode === "backward" ? "← from" : "→ to";
    return (
      "<ul class='flow-tree'>" +
      node.edges
        .map((edge) => {
          const t = edge.tx;
          const child = edge.child;
          const cycleNote = child.cycle ? " <span class='badge badge-warn'>Cycle detected</span>" : "";
          return (
            "<li>" +
            "<div class='flow-edge-card'>" +
            "<div><strong>" + escapeHtml(fmtEth(t.value, 6)) + " ETH</strong> " +
            "<span class='badge badge-onchain'>✓ " + escapeHtml(t.provenance) + "</span> " +
            escapeHtml(arrow) + " <strong>" + escapeHtml(child.label) + "</strong> " +
            "<span class='mono muted'>" + escapeHtml(shortHash(child.address)) + "</span>" + cycleNote + "</div>" +
            "<div class='muted mono'>tx " + escapeHtml(shortHash(t.hash)) + " | block " + escapeHtml(t.block) + " | " + escapeHtml(t.time) + "</div>" +
            "</div>" +
            (child.cycle ? "" : renderFlowTreeHtml(child, mode)) +
            "</li>"
          );
        })
        .join("") +
      "</ul>"
    );
  }

  async function submitFundFlow(event) {
    event.preventDefault();
    const out = el("flow-results");
    try {
      const mode = el("flow-mode").value;
      const start = encodeURIComponent(el("flow-start").value.trim());
      const dst = encodeURIComponent(el("flow-dst").value.trim());
      const depth = encodeURIComponent(el("flow-depth").value);
      const qs = "?mode=" + encodeURIComponent(mode) + "&start=" + start + "&dst=" + dst + "&depth=" + depth;
      const data = await apiGet("/api/fund-flow" + qs);
      clearAlert();

      const disclaimer =
        "<p class='muted'><span class='badge badge-inferred'>≈ " + escapeHtml(data.notes.chaining_provenance) + "</span> " +
        escapeHtml(data.notes.disclaimer) + "</p>";

      if (data.mode === "paths") {
        if (!data.paths.length) {
          out.innerHTML = "<p class='muted'>No time-ordered transfer paths found within " + escapeHtml(data.depth) + " hops.</p>";
          return;
        }
        out.innerHTML =
          "<h3>Paths: " + escapeHtml(data.start_label) + " → " + escapeHtml(data.dst_label) + " (" + data.paths.length + ")</h3>" +
          data.paths
            .map(
              (chain, idx) =>
                "<div class='flow-edge-card'><strong>Path #" + (idx + 1) + " (" + chain.length + " hop(s))</strong>" +
                chain
                  .map(
                    (t) =>
                      "<div>" + escapeHtml(t.from_label) + " → " + escapeHtml(t.to_label) + ": <strong>" +
                      escapeHtml(fmtEth(t.value, 6)) + " ETH</strong> <span class='mono muted'>(block " + escapeHtml(t.block) + ")</span></div>"
                  )
                  .join("") +
                "</div>"
            )
            .join("") +
          disclaimer;
        return;
      }

      const treeHtml = renderFlowTreeHtml(data.tree, data.mode);
      out.innerHTML =
        "<h3>" + escapeHtml(data.mode.toUpperCase()) + " Trace from " + escapeHtml(data.start_label) +
        " <span class='mono muted'>(" + escapeHtml(shortHash(data.start)) + ")</span></h3>" +
        (treeHtml || "<p class='muted'>No matching transfers found for this wallet.</p>") +
        disclaimer;
      announce("Fund flow trace complete.");
    } catch (err) {
      out.innerHTML = "<p class='badge badge-err'>Trace Error</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  // ---- Relationship Graph (Accessible SVG + Metrics)
  function renderGraphSvg(data) {
    const container = el("graph-svg-container");
    container.innerHTML = "";
    const activeNodes = data.nodes.filter((n) => n.activity > 0);
    if (!activeNodes.length || !data.edges.length) {
      container.innerHTML = "<p class='muted'>No ETH transfers on-chain yet to visualize.</p>";
      return;
    }

    const ns = "http://www.w3.org/2000/svg";
    const width = 560;
    const height = 400;
    const cx = width / 2;
    const cy = height / 2;
    const radius = Math.min(width, height) * 0.34;

    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Circular directed graph of wallet ETH transfers");

    const defs = document.createElementNS(ns, "defs");
    const marker = document.createElementNS(ns, "marker");
    marker.setAttribute("id", "arrow-head");
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "9");
    marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "6");
    marker.setAttribute("markerHeight", "6");
    marker.setAttribute("orient", "auto-start-reverse");
    const arrowPath = document.createElementNS(ns, "path");
    arrowPath.setAttribute("d", "M 0 1 L 10 5 L 0 9 z");
    arrowPath.setAttribute("class", "svg-arrow-head");
    marker.appendChild(arrowPath);
    defs.appendChild(marker);
    svg.appendChild(defs);

    const pos = new Map();
    activeNodes.forEach((node, i) => {
      const angle = (2 * Math.PI * i) / activeNodes.length - Math.PI / 2;
      pos.set(node.address, {
        x: cx + radius * Math.cos(angle),
        y: cy + radius * Math.sin(angle),
      });
    });

    data.edges.forEach((edge) => {
      const p1 = pos.get(edge.from);
      const p2 = pos.get(edge.to);
      if (!p1 || !p2) return;
      const dx = p2.x - p1.x;
      const dy = p2.y - p1.y;
      const dist = Math.hypot(dx, dy) || 1;
      const pad = 26;
      const x1 = p1.x + (dx / dist) * pad;
      const y1 = p1.y + (dy / dist) * pad;
      const x2 = p2.x - (dx / dist) * pad;
      const y2 = p2.y - (dy / dist) * pad;

      const line = document.createElementNS(ns, "line");
      line.setAttribute("x1", x1.toFixed(1));
      line.setAttribute("y1", y1.toFixed(1));
      line.setAttribute("x2", x2.toFixed(1));
      line.setAttribute("y2", y2.toFixed(1));
      line.setAttribute("class", "svg-edge-line");
      line.setAttribute("marker-end", "url(#arrow-head)");
      const title = document.createElementNS(ns, "title");
      title.textContent = edge.from_label + " -> " + edge.to_label + ": " + fmtEth(edge.weight, 4) + " ETH (" + edge.tx_count + " tx)";
      line.appendChild(title);
      svg.appendChild(line);

      const label = document.createElementNS(ns, "text");
      label.setAttribute("x", ((x1 + x2) / 2).toFixed(1));
      label.setAttribute("y", (((y1 + y2) / 2) - 6).toFixed(1));
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("class", "svg-edge-label");
      label.textContent = fmtEth(edge.weight, 2) + " ETH";
      svg.appendChild(label);
    });

    activeNodes.forEach((node) => {
      const p = pos.get(node.address);
      const group = document.createElementNS(ns, "g");
      const circle = document.createElementNS(ns, "circle");
      circle.setAttribute("cx", p.x.toFixed(1));
      circle.setAttribute("cy", p.y.toFixed(1));
      circle.setAttribute("r", "22");
      circle.setAttribute("class", "svg-node-circle");
      const title = document.createElementNS(ns, "title");
      title.textContent = node.label + " (" + node.address + ") | Activity: " + node.activity;
      group.appendChild(title);
      group.appendChild(circle);

      const text = document.createElementNS(ns, "text");
      text.setAttribute("x", p.x.toFixed(1));
      text.setAttribute("y", (p.y + 4).toFixed(1));
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("class", "svg-node-text");
      text.textContent = node.label;
      group.appendChild(text);
      svg.appendChild(group);
    });

    container.appendChild(svg);
  }

  async function loadGraph() {
    try {
      const data = await apiGet("/api/graph");
      clearAlert();
      const pathText = data.largest_path.length
        ? data.largest_path.map((p) => p.label).join(" → ") + " (" + fmtEth(data.largest_path_total, 4) + " ETH)"
        : "None";
      renderKpis("graph-metrics-grid", [
        { label: "Nodes / Edges", value: data.node_count + " / " + data.edge_count },
        { label: "Active Wallets", value: String(data.connected_nodes) },
        { label: "Most Active (Inferred)", value: data.most_active_label || "-" },
        { label: "Top Incoming", value: data.top_incoming_label || "-" },
        { label: "Top Outgoing", value: data.top_outgoing_label || "-" },
        { label: "Largest Path (Inferred)", value: pathText },
      ]);
      renderGraphSvg(data);

      const edgesRoot = el("graph-edges-container");
      if (!data.edges.length) {
        edgesRoot.innerHTML = "<p class='muted'>No directed edges recorded yet.</p>";
      } else {
        edgesRoot.innerHTML = data.edges
          .map(
            (e) =>
              "<div class='flow-edge-card'><strong>" + escapeHtml(e.from_label) + " → " + escapeHtml(e.to_label) + "</strong>: " +
              escapeHtml(fmtEth(e.weight, 6)) + " ETH (" + escapeHtml(e.tx_count) + " tx)</div>"
          )
          .join("");
      }

      const matrixRoot = el("graph-matrix-container");
      if (data.matrix) {
        const header = "<tr><th scope='col'>From \\ To</th>" + data.matrix.labels.map((l) => "<th scope='col'>" + escapeHtml(l) + "</th>").join("") + "</tr>";
        const rows = data.matrix.rows
          .map(
            (row, idx) =>
              "<tr><th scope='row'>" + escapeHtml(data.matrix.labels[idx]) + "</th>" +
              row.map((cell) => "<td>" + (cell ? escapeHtml(fmtEth(cell, 3)) : "·") + "</td>").join("") +
              "</tr>"
          )
          .join("");
        matrixRoot.innerHTML =
          "<h4>Adjacency Matrix (ETH)</h4><table><caption class='sr-only'>Wallet-to-wallet ETH adjacency matrix</caption><thead>" +
          header + "</thead><tbody>" + rows + "</tbody></table>";
      } else {
        matrixRoot.innerHTML = "";
      }
      announce("Relationship graph updated.");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  async function exportGraphPng() {
    try {
      const data = await apiPost("/api/graph/png", {});
      showAlert("Saved PNG graph to reports/" + data.filename, "ok");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- Analytics
  async function loadAnalytics() {
    try {
      const data = await apiGet("/api/analytics");
      clearAlert();
      renderKpis("analytics-kpis", [
        { label: "Total Transactions", value: String(data.total_transactions) },
        { label: "Failed / Reverted", value: String(data.failed_transactions) },
        { label: "Successful Transfers", value: String(data.transfer_count) },
        { label: "Total ETH Moved", value: fmtEth(data.total_eth, 4) + " ETH" },
        { label: "Average Value", value: fmtEth(data.average, 4) + " ETH" },
        { label: "Total Gas Fees", value: fmtEth(data.total_fees, 8) + " ETH" },
      ]);
      const largestEl = el("analytics-largest");
      if (data.largest) {
        largestEl.innerHTML =
          "<h3>Largest Transfer <span class='badge badge-onchain'>✓ " + escapeHtml(data.provenance) + "</span></h3>" +
          "<p><strong>" + escapeHtml(fmtEth(data.largest.value, 6)) + " ETH</strong> in block " + escapeHtml(data.largest.block) + "</p>" +
          "<p class='mono'>Hash: " + escapeHtml(data.largest.hash) + "</p>" +
          "<p class='mono'>From: " + escapeHtml(data.largest.from) + " → To: " + escapeHtml(data.largest.to) + "</p>";
      } else {
        largestEl.innerHTML = "<p class='muted'>No ETH transfers recorded yet.</p>";
      }

      const tbody = el("analytics-table-body");
      if (!data.per_wallet.length) {
        tbody.innerHTML = "<tr><td colspan='6' class='muted'>No transfer activity yet.</td></tr>";
      } else {
        tbody.innerHTML = data.per_wallet
          .map(
            (w, idx) =>
              "<tr>" +
              "<td>" + (idx + 1) + "</td>" +
              "<td><strong>" + escapeHtml(w.label) + "</strong></td>" +
              "<td class='mono'>" + escapeHtml(shortHash(w.address)) + "</td>" +
              "<td>" + escapeHtml(w.total_txs) + "</td>" +
              "<td>" + escapeHtml(fmtEth(w.in_eth, 4)) + " ETH (" + escapeHtml(w.in_count) + ")</td>" +
              "<td>" + escapeHtml(fmtEth(w.out_eth, 4)) + " ETH (" + escapeHtml(w.out_count) + ")</td>" +
              "</tr>"
          )
          .join("");
      }
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- Reports
  async function loadReports() {
    try {
      const data = await apiGet("/api/reports");
      const tbody = el("reports-table-body");
      if (!data.files.length) {
        tbody.innerHTML = "<tr><td colspan='4' class='muted'>No report files generated yet.</td></tr>";
        return;
      }
      tbody.innerHTML = data.files
        .map(
          (f) =>
            "<tr>" +
            "<td class='mono'>" + escapeHtml(f.name) + "</td>" +
            "<td>" + escapeHtml(f.size_bytes) + " B</td>" +
            "<td>" + escapeHtml(f.modified_utc) + "</td>" +
            "<td class='button-row'>" +
            "<button type='button' class='btn btn-secondary btn-sm btn-preview-report' data-file='" + escapeHtml(f.name) + "'>Preview</button>" +
            "<a class='btn btn-secondary btn-sm' href='/api/reports/download?file=" + encodeURIComponent(f.name) + "&download=1'>Download</a>" +
            "</td>" +
            "</tr>"
        )
        .join("");

      Array.from(document.querySelectorAll(".btn-preview-report")).forEach((btn) => {
        btn.addEventListener("click", () => previewReport(btn.getAttribute("data-file")));
      });
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  async function previewReport(filename) {
    const pane = el("report-preview");
    const url = "/api/reports/download?file=" + encodeURIComponent(filename);
    if (filename.toLowerCase().endsWith(".png")) {
      pane.innerHTML = "<img src='" + escapeHtml(url) + "' alt='Generated wallet relationship graph PNG'>";
      return;
    }
    try {
      const resp = await fetch(url, { credentials: "same-origin" });
      if (!resp.ok) throw new Error("Could not load preview.");
      const text = await resp.text();
      pane.innerHTML = "<pre>" + escapeHtml(text) + "</pre>";
    } catch (err) {
      pane.innerHTML = "<p class='badge badge-err'>Preview Failed</p><p>" + escapeHtml(err.message) + "</p>";
    }
  }

  async function generateReports() {
    try {
      const data = await apiPost("/api/reports", {});
      showAlert("Generated reports: " + data.files.join(", "), "ok");
      loadReports();
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- Identity Registry
  async function loadIdentities(address) {
    try {
      const qs = address ? "?address=" + encodeURIComponent(address) : "";
      const data = await apiGet("/api/identities" + qs);
      const tbody = el("identities-table-body");
      if (!data.records.length) {
        tbody.innerHTML = "<tr><td colspan='4' class='muted'>No wallet identity records found.</td></tr>";
        return;
      }
      tbody.innerHTML = data.records
        .map((r) => {
          const badgeClass =
            r.verification_status === "verified"
              ? "badge-onchain"
              : r.verification_status === "inferred"
              ? "badge-inferred"
              : "badge-warn";
          const meta = [r.organization, r.project, r.label].filter(Boolean).join(" / ") || "-";
          const urls = (r.evidence_urls || [])
            .map((u) => {
              const safe = safeHttpUrl(u);
              return safe
                ? "<a href='" + escapeHtml(safe) + "' target='_blank' rel='noopener noreferrer'>" + escapeHtml(safe) + "</a>"
                : "<span class='muted'>" + escapeHtml(u) + " (blocked URL)</span>";
            })
            .join("<br>") || "-";
          return (
            "<tr>" +
            "<td class='mono'>" + escapeHtml(r.address) + "</td>" +
            "<td>" + escapeHtml(meta) + "</td>" +
            "<td><span class='badge " + badgeClass + "'>" + escapeHtml(r.verification_status) + "</span></td>" +
            "<td>" + urls + "</td>" +
            "</tr>"
          );
        })
        .join("");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  async function submitIdentity(event) {
    event.preventDefault();
    try {
      const data = await apiPost("/api/identities", {
        address: el("id-address").value.trim(),
        organization: el("id-org").value.trim() || null,
        project: el("id-project").value.trim() || null,
        label: el("id-label").value.trim() || null,
        verification_status: el("id-status").value || null,
        evidence_urls: el("id-evidence").value.trim(),
      });
      showAlert("Saved identity record for " + data.record.address, "ok");
      loadIdentities("");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- GitHub & npm Intelligence
  async function searchGithub(event) {
    event.preventDefault();
    const out = el("gh-results");
    try {
      const q = encodeURIComponent(el("gh-query").value.trim());
      const data = await apiGet("/api/github/search?q=" + q + "&limit=10");
      clearAlert();
      if (!data.repositories.length) {
        out.innerHTML = "<p class='muted'>No public repositories matched.</p>";
        return;
      }
      out.innerHTML = data.repositories
        .map(
          (r) =>
            "<div class='flow-edge-card'>" +
            "<div><strong>" + escapeHtml(r.full_name) + "</strong> (" + escapeHtml(r.language || "n/a") + ")</div>" +
            "<div class='muted'>" + escapeHtml(r.description || "No description") + "</div>" +
            "<div>Stars: " + escapeHtml(r.stars) + " | Forks: " + escapeHtml(r.forks) + "</div>" +
            "</div>"
        )
        .join("");
    } catch (err) {
      out.innerHTML = "<p class='badge badge-err'>GitHub Error</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  async function inspectGithubRepo(event) {
    event.preventDefault();
    const out = el("gh-results");
    try {
      const name = encodeURIComponent(el("gh-repo-name").value.trim());
      const data = await apiGet("/api/github/repo?name=" + name);
      clearAlert();
      const repo = data.repository;
      const m = data.maintenance;
      out.innerHTML =
        "<h4>" + escapeHtml(repo.full_name) + "</h4>" +
        "<p>" + escapeHtml(repo.description || "-") + "</p>" +
        "<p>Stars: " + escapeHtml(repo.stars) + " | Forks: " + escapeHtml(repo.forks) + " | Archived: " + escapeHtml(repo.archived) + "</p>" +
        "<p>Maintenance estimate: <span class='badge badge-inferred'>" + escapeHtml(m.status) + "</span> (" + escapeHtml(m.days_since_last_push) + " days since push)</p>" +
        "<p>Latest sampled commit: " + escapeHtml(data.latest_commit_at || "n/a") + " | Contributors sampled: " + escapeHtml(data.contributors.length) + " | Issues sampled: " + escapeHtml(data.issues_sample_count) + "</p>";
    } catch (err) {
      out.innerHTML = "<p class='badge badge-err'>GitHub Error</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  async function inspectNpmPackage(event) {
    event.preventDefault();
    const out = el("npm-results");
    try {
      const name = encodeURIComponent(el("npm-pkg-name").value.trim());
      const p = await apiGet("/api/npm/package?name=" + name);
      clearAlert();
      const deps = Object.entries(p.dependencies || {});
      out.innerHTML =
        "<h4>" + escapeHtml(p.name) + " <span class='badge badge-source'>" + escapeHtml(p.latest_version || "n/a") + "</span></h4>" +
        "<p>" + escapeHtml(p.description || "-") + "</p>" +
        "<p>Published: " + escapeHtml(p.published_at || "n/a") + "</p>" +
        "<p>Dependencies (" + deps.length + "): " +
        (deps.slice(0, 12).map(([k, v]) => "<code>" + escapeHtml(k + "@" + v) + "</code>").join(", ") || "none") +
        "</p>";
    } catch (err) {
      out.innerHTML = "<p class='badge badge-err'>npm Error</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  async function inspectNpmGraph() {
    const out = el("npm-results");
    try {
      const name = encodeURIComponent(el("npm-pkg-name").value.trim());
      const data = await apiGet("/api/npm/graph?name=" + name + "&depth=2&max_nodes=50");
      clearAlert();
      out.innerHTML =
        "<h4>Dependency Graph: " + escapeHtml(data.root_package) + "</h4>" +
        "<p>Packages: " + escapeHtml(data.node_count) + " | Edges: " + escapeHtml(data.edge_count) + " | Truncated: " + escapeHtml(data.truncated) + "</p>" +
        "<p>Unresolved: " + escapeHtml(data.unresolved_packages.join(", ") || "none") + "</p>" +
        "<div><strong>Most depended-on packages:</strong><ul>" +
        data.critical_packages
          .slice(0, 10)
          .map((c) => "<li><code>" + escapeHtml(c.name) + "</code> (used by " + escapeHtml(c.dependent_package_count) + " package(s))</li>")
          .join("") +
        "</ul></div>";
    } catch (err) {
      out.innerHTML = "<p class='badge badge-err'>npm Graph Error</p><p>" + escapeHtml(err.message) + "</p>";
      showAlert(err.message, "err");
    }
  }

  // ---- Security & Quality Parameters
  async function loadSecurity() {
    try {
      const data = await apiGet("/api/security");
      clearAlert();
      const passCount = data.checks.filter((c) => c.status === "PASS").length;
      renderKpis("security-summary-grid", [
        { label: "Security Audit", value: passCount + " / " + data.checks.length + " PASS" },
        { label: "UI Bind Host", value: data.parameters.bind_host + ":" + data.parameters.port },
        { label: "CSRF Protection", value: data.parameters.require_csrf_for_mutations ? "Enforced" : "Off" },
        { label: "Transfer Cap", value: data.parameters.max_transfer_eth + " ETH" },
        { label: "Rate Limit", value: data.parameters.rate_limit_requests_per_minute + " req/min" },
        { label: "Block Cache", value: data.cache.cached_blocks + " blocks (" + data.cache.cache_hits + " hits)" },
      ]);
      el("security-checks-body").innerHTML = data.checks
        .map(
          (c) =>
            "<tr>" +
            "<td class='mono'>" + escapeHtml(c.id) + "</td>" +
            "<td>" + escapeHtml(c.category) + "</td>" +
            "<td><strong>" + escapeHtml(c.parameter) + "</strong></td>" +
            "<td class='mono'>" + escapeHtml(c.configured_value) + "</td>" +
            "<td><span class='badge " + (c.status === "PASS" ? "badge-onchain" : "badge-warn") + "'>" + escapeHtml(c.status) + "</span></td>" +
            "<td>" + escapeHtml(c.detail) + "</td>" +
            "</tr>"
        )
        .join("");
      const auditBody = el("security-audit-body");
      if (auditBody) {
        const events = data.audit_events || [];
        if (!events.length) {
          auditBody.innerHTML = "<tr><td colspan='4' class='muted'>No security or mutation events recorded in this session yet.</td></tr>";
        } else {
          auditBody.innerHTML = events
            .map(
              (ev) =>
                "<tr>" +
                "<td class='mono'>" + escapeHtml(ev.timestamp_utc) + "</td>" +
                "<td class='mono'>" + escapeHtml(ev.event_type) + "</td>" +
                "<td><span class='badge " + (ev.outcome === "OK" ? "badge-onchain" : "badge-err") + "'>" + escapeHtml(ev.outcome) + "</span></td>" +
                "<td class='mono'>" + escapeHtml(ev.detail) + "</td>" +
                "</tr>"
            )
            .join("");
        }
      }
      announce("Security posture audit completed.");
    } catch (err) {
      showAlert(err.message, "err");
    }
  }

  // ---- Event Wiring
  function bindEvents() {
    el("btn-refresh-status").addEventListener("click", loadStatus);
    el("btn-reconnect-node").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/reconnect", { clear_cache: true });
        setConnectionPill(res.connected, res.connected ? res.url : "offline");
        loadStatus();
      } catch (err) {
        showAlert(err.message, "err");
      }
    });
    el("btn-refresh-wallets").addEventListener("click", loadWallets);
    el("transfer-form").addEventListener("submit", submitTransfer);
    el("tx-filter-form").addEventListener("submit", (e) => {
      e.preventDefault();
      loadTransactions(false);
    });
    el("btn-tx-force-refresh").addEventListener("click", () => loadTransactions(true));
    el("flow-mode").addEventListener("change", () => {
      const showDst = el("flow-mode").value === "paths";
      el("flow-dst-wrap").hidden = !showDst;
      el("flow-dst").required = showDst;
    });
    el("flow-form").addEventListener("submit", submitFundFlow);
    el("btn-refresh-graph").addEventListener("click", loadGraph);
    el("btn-export-png").addEventListener("click", exportGraphPng);
    el("btn-refresh-analytics").addEventListener("click", loadAnalytics);
    el("btn-generate-reports").addEventListener("click", generateReports);
    el("btn-refresh-reports").addEventListener("click", loadReports);
    el("btn-refresh-identities").addEventListener("click", () => loadIdentities(""));
    el("identity-form").addEventListener("submit", submitIdentity);
    el("identity-lookup-form").addEventListener("submit", (e) => {
      e.preventDefault();
      loadIdentities(el("id-lookup-addr").value.trim());
    });
    el("gh-search-form").addEventListener("submit", searchGithub);
    el("gh-repo-form").addEventListener("submit", inspectGithubRepo);
    el("npm-pkg-form").addEventListener("submit", inspectNpmPackage);
    el("btn-npm-graph").addEventListener("click", inspectNpmGraph);
    el("btn-refresh-security").addEventListener("click", loadSecurity);
  }

  document.addEventListener("DOMContentLoaded", async () => {
    initTheme();
    initTabs();
    bindEvents();
    try {
      await initSession();
    } catch (_e) {
      // ignore initial session failure; loadStatus handles feedback
    }
    loadStatus();
  });
})();
