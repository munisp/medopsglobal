(() => {
  const money = (n) =>
    (n / 100).toLocaleString("en-US", {
      style: "currency",
      currency: "USD",
      maximumFractionDigits: 0,
    });
  const label = (k) =>
    k.replaceAll("_", " ").replace(/^./, (s) => s.toUpperCase());
  const card = (name, n) =>
    "<div>" + esc(name) + "<strong>" + esc(n) + "</strong></div>";
  function metrics(v, level = 0) {
    if (v == null) return "—";
    if (typeof v !== "object") return esc(v);
    const fields = Object.entries(v);
    if (!fields.length) return "None";
    return (
      '<dl class="cm-values">' +
      fields
        .map(
          ([k, val]) =>
            "<div><dt>" +
            esc(Array.isArray(v) ? "Item " + (+k + 1) : label(k)) +
            "</dt><dd>" +
            (typeof val === "number" && k.endsWith("_cents")
              ? money(val)
              : metrics(val, level + 1)) +
            "</dd></div>",
        )
        .join("") +
      "</dl>"
    );
  }
  function twin(data) {
    const a = data.twin;
    if (!a)
      return "<p>Simulation unavailable. Supply approved staffing, cost and collection assumptions.</p>";
    const fields = {
      staff: "Staff",
      daily_capacity: "Cases per staff day",
      inflow: "Daily arrivals",
      backlog: "Initial backlog",
      denial_bps: "Denied (basis points)",
      appeal_bps: "Appeals won (basis points)",
      allowed: "Allowed per case (cents)",
      cost: "Cost per case (cents)",
      salary: "Daily pay per staff (cents)",
      lag: "Payment delay (days)",
      rate: "Contract rate change (%)",
    };
    return (
      '<p>Compare 300 simulated 90-day paths. Change staffing, collection delays or contract terms without altering operational records.</p><form id="cmSim"><div class="cm-fields">' +
      Object.entries(fields)
        .map(
          ([k, name]) =>
            "<label>" +
            name +
            '<input type="number" name="' +
            k +
            '" value="' +
            Number(a[k] ?? 0) +
            '" required></label>',
        )
        .join("") +
      '</div><div class="actions"><button class="primary">Compare scenarios</button><button type="reset">Reset assumptions</button></div></form><div id="cmForecast" aria-live="polite"></div>'
    );
  }
  function forecast(r) {
    const a = r.baseline,
      b = r.scenario;
    const amounts = [...a.trajectory, ...b.trajectory].map((x) => x.net);
    const min = Math.min(0, ...amounts),
      max = Math.max(0, ...amounts);
    const y = (n) => 145 - (125 * (n - min)) / Math.max(1, max - min);
    const line = (v, color) =>
      '<polyline fill="none" stroke="' +
      color +
      '" stroke-width="3" points="' +
      v.trajectory.map((x, i) => 10 + i * 60 + "," + y(x.net)).join(" ") +
      '"/>';
    return (
      '<h3>90-day net cash</h3><div class="iqMetrics">' +
      card("Baseline median", money(a.net_cents[1])) +
      card("Scenario median", money(b.net_cents[1])) +
      card("Median difference", money(r.delta)) +
      card("Cases remaining", b.backlog[1]) +
      "</div><p>Scenario range, 10th to 90th percentile · " +
      money(b.net_cents[0]) +
      " to " +
      money(b.net_cents[2]) +
      '</p><figure class="cm-curve"><figcaption>Median cash by day · <b>Baseline</b> / <strong>Scenario</strong></figcaption><svg role="img" aria-label="Baseline and scenario net cash from day 10 to day 90" viewBox="0 0 510 177"><path stroke="#899caf" stroke-dasharray="4 4" d="M10 ' +
      y(0) +
      ' H495"/>' +
      line(a, "#5553ad") +
      line(b, "#05776b") +
      '<text x="10" y="169">Day 10</text><text x="436" y="169">Day 90</text></svg></figure><details><summary>Cash and backlog by day</summary>' +
      metrics(b.trajectory) +
      "</details><h3>Contract margins at the proposed rate</h3>" +
      r.contracts
        .map(
          (x) =>
            "<p>" +
            esc(x.payer) +
            " · " +
            money(x.current_cents) +
            " to " +
            money(x.scenario_cents) +
            "</p>",
        )
        .join("") +
      "<p>Historical offsets, when approved, apply only to day 90. Rates apply to contract margins only. Cash projections start with zero opening cash and exclude pending receipts after day 90.</p>"
    );
  }
  window.showCommand = async () => {
    $("workspace").innerHTML =
      '<label>EXECUTIVE ANALYTICS</label><h1>Command center</h1><div id="cm" role="region" aria-label="Command center">Loading latest analysis…</div>';
    const container = $("cm");
    try {
      const data = await call("/command");
      if (container !== $("cm")) return;
      const agents = data.agents;
      const post = (action, extra) =>
        call("/command", { action, run: data.run, ...extra });
      const reviews = Object.values(agents).filter(
        (a) => a.status === "Review",
      ).length;
      const decisions = data.decisions;
      container.innerHTML =
        '<div class="cm-stamp">' +
        (data.synthetic ? "Synthetic exercise" : "Workspace") +
        " · Revision " +
        data.revision +
        " · " +
        esc(new Date(data.created * 1000).toLocaleString()) +
        ' <button id="cmRefresh">Refresh</button></div><div class="iqMetrics">' +
        card("Outstanding", money(agents.Revenue.metrics.open_cents)) +
        card("Review alerts", reviews) +
        card("Discovery signals", agents.Population.metrics.discovery) +
        card(
          "Measure gaps",
          Object.values(agents.Quality.metrics.gaps).reduce((a, b) => a + b, 0),
        ) +
        "</div>" +
        '<section class="viz"><h2>Ask the analytics team</h2><form id="cmAsk" class="actions"><input aria-label="Analytical question" maxlength="240" required placeholder="Which denials are increasing?"><button>Ask</button></form><p role="status" id="cmAnswer"></p></section>' +
        '<section class="viz"><h2>Healthcare digital twin</h2>' +
        twin(data) +
        (data.cohort
          ? "<h3>Cohort progression</h3><p>Expected group sizes under fixed transition rates. For population planning only.</p>" +
            metrics(data.cohort) +
            '<form id="cmCohort" class="actions"><label>Periods <input type="number" min="1" max="12" value="4" required></label><button>Project cohort</button></form><div id="cmTimeline" aria-live="polite"></div>'
          : "") +
        "</section>" +
        '<section class="viz"><h2>Agent findings</h2><p>Review, acknowledge or flag for escalation. Decisions are recorded internally. No claims or clinical records are changed.</p><label>Filter agents <select id="cmFilter"><option>All</option><option>Review</option><option>Monitor</option><option>Unavailable</option></select></label><div id="cmAgents"></div></section>' +
        (data.fleet
          ? '<section class="viz"><h2>Batch analysis</h2>' +
            metrics(data.fleet) +
            "</section>"
          : "");
      $("cmRefresh").onclick = showCommand;
      function render() {
        $("cmAgents").innerHTML =
          Object.entries(agents)
            .filter(
              ([, v]) =>
                $("cmFilter").value === "All" ||
                v.status === $("cmFilter").value,
            )
            .map(
              ([k, v]) =>
                '<details class="cm-agent" data-name="' +
                esc(k) +
                '"><summary><span class="cm-tag" data-state="' +
                esc(v.status) +
                '">' +
                esc(v.status) +
                "</span> <b>" +
                esc(k) +
                "</b> · " +
                esc(v.summary) +
                "</summary><p>" +
                esc(v.action) +
                "</p>" +
                metrics(v.metrics) +
                (decisions[k]
                  ? "<p>" +
                    esc(decisions[k].decision) +
                    " · " +
                    esc(decisions[k].reference) +
                    "</p>"
                  : v.status === "Review"
                    ? '<form class="actions"><input aria-label="Internal reference for ' +
                      esc(k) +
                      '" placeholder="Internal ticket reference" maxlength="80" required><button value="Acknowledged">Acknowledge</button><button value="Escalated">Escalate</button></form>'
                    : "") +
                "</details>",
            )
            .join("") || "<p>No matching agents.</p>";
      }
      render();
      $("cmFilter").onchange = render;
      container.onsubmit = async (e) => {
        e.preventDefault();
        const f = e.target,
          button = e.submitter;
        button.disabled = true;
        try {
          if (f.id === "cmCohort") {
            const r = await post("project", {
              steps: Number(f.querySelector("input").value),
            });
            if (container === $("cm"))
              $("cmTimeline").innerHTML = metrics(r.timeline);
          } else if (f.id === "cmSim") {
            const changes = Object.fromEntries(
              [...new FormData(f)].map(([k, v]) => [k, Number(v)]),
            );
            const rate = changes.rate;
            delete changes.rate;
            const out = await post("simulate", { changes, rate });
            if (container === $("cm"))
              $("cmForecast").innerHTML = forecast(out);
          } else if (f.id === "cmAsk") {
            const r = await post("ask", {
              question: f.querySelector("input").value,
            });
            if (container !== $("cm")) return;
            $("cmAnswer").textContent =
              r.agent + " · " + r.answer + ". " + r.action + ".";
            $("cmFilter").value = "All";
            render();
            for (const d of container.querySelectorAll("[data-name]"))
              d.open = d.dataset.name === r.agent;
          } else {
            const agent = f.closest("details").dataset.name;
            decisions[agent] = await post("review", {
              agent,
              decision: button.value,
              reference: f.querySelector("input").value,
            });
            if (container === $("cm")) render();
          }
        } catch {
          dashboard.notice(
            "Check the values and refresh if the revision changed.",
          );
        } finally {
          button.disabled = false;
        }
      };
      if ($("cmSim"))
        $("cmSim").onreset = () => {
          $("cmForecast").innerHTML = "";
        };
    } catch {
      container.textContent =
        "Analysis unavailable. Check access, source data or approval.";
    }
  };
})();
