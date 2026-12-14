(() => {
  const labels = {
    seed: "Scenario seed",
    staff: "Practice staff",
    proposal_bps: "Proposed rate change (bps)",
    pursuit_cost: "Cost per appeal (cents)",
    inflow: "Daily claims",
    lag: "Payment delay (days)",
    eligibility_pct: "Eligibility signal coverage (%)",
    correction_pct: "Issues fixed before filing (%)",
    defect_bps: "File defects (bps)",
    surprise_bps: "Unexpected denials (bps)",
    posting_bps: "Posting errors (bps)",
    appeal_bps: "Appeals won (bps)",
    outage_days: "Payer interruption (days)",
    support_pct: "Evidence retained (%)",
    virtual_users: "Simulated users",
    core_down: "Core downtime (s)",
    analytics_down: "Analytics downtime (s)",
    backup_seconds: "Backup interval (s)",
    restore_seconds: "Restore time (s)",
    paths: "Simulation paths",
    months: "Horizon (months)",
    capital: "Initial capital ($)",
    customers: "Starting customers",
    price: "Monthly fee ($)",
    leads: "Leads per month",
    win_bps: "Conversion (bps)",
    churn_bps: "Monthly churn (bps)",
    slots: "Onboarding slots / month",
    fixed: "Fixed cost ($ / month)",
    accounts_per_staff: "Customers per employee",
    salary: "Monthly cost per employee ($)",
    cloud: "Cloud ($ / customer)",
    inference: "AI ($ / customer)",
    cac: "Acquisition ($ / win)",
    setup: "Setup ($ / activation)",
  };
  const money = (n) =>
    n.toLocaleString("en-US", {
      style: "currency",
      currency: "USD",
      maximumFractionDigits: 0,
    });
  const fmt = (x) =>
    x.value === null
      ? "Pending"
      : x.value.toLocaleString("en-US", { maximumFractionDigits: 5 }) + x.unit;
  const card = (a, b) =>
    "<div><dt>" + esc(a) + "</dt><dd>" + esc(String(b)) + "</dd></div>";
  function plot(rows) {
    const max = Math.max(1000000, ...rows.map((x) => x.mrr[2]));
    const xy = (r, i) =>
      [
        15 + ((r.month - 1) * 570) / Math.max(1, rows.length - 1),
        170 - (r.mrr[i] * 155) / max,
      ].join(",");
    const band = rows
      .map((r) => xy(r, 0))
      .concat([...rows].reverse().map((r) => xy(r, 2)))
      .join(" ");
    const target = 170 - 155000000 / max;
    return (
      '<svg role="img" viewBox="0 0 600 190" aria-label="Monthly recurring revenue, median and tenth to ninetieth percentiles"><polygon fill="#bde5de" points="' +
      band +
      '"/><path stroke="#aa5500" stroke-dasharray="6 4" stroke-width="2" d="M15 ' +
      target +
      ' H585"/><polyline fill="none" stroke="#00675f" stroke-width="3" points="' +
      rows.map((r) => xy(r, 1)).join(" ") +
      '"/><text x="15" y="187">Month 1</text><text x="585" y="187" text-anchor="end">Month ' +
      rows.length +
      "</text></svg>"
    );
  }
  function table(headers, rows) {
    return (
      '<div class="lab-scroll" tabindex="0"><table><thead><tr>' +
      headers.map((x) => '<th scope="col">' + esc(x) + "</th>").join("") +
      "</tr></thead><tbody>" +
      rows
        .map(
          (row) =>
            "<tr>" +
            row.map((x) => "<td>" + esc(String(x)) + "</td>").join("") +
            "</tr>",
        )
        .join("") +
      "</tbody></table></div>"
    );
  }
  window.showSimulation = async () => {
    $("workspace").innerHTML =
      '<section id="lab"><label>MEDOPS IQ · SYNTHETIC ONLY</label><h1>Simulation Lab</h1><p>Compare payer policies, staffing and growth. No live claims or customer records are used. Results cannot authorize production.</p><div id="labBody" role="region" aria-label="Scenario controls">Loading…</div></section>';
    const host = $("labBody");
    try {
      const { fields, presets, history } = await call("/simulation");
      if (host !== $("labBody")) return;
      const input = (k) =>
        "<label>" +
        esc(labels[k]) +
        '<input type="number" name="' +
        k +
        '" min="' +
        fields[k][1] +
        '" max="' +
        fields[k][2] +
        '" required value="' +
        fields[k][0] +
        '"></label>';
      const groups = [
        [
          "Practice and payer",
          [
            "staff",
            "proposal_bps",
            "pursuit_cost",
            "inflow",
            "lag",
            "eligibility_pct",
            "correction_pct",
            "defect_bps",
            "surprise_bps",
            "posting_bps",
            "appeal_bps",
            "outage_days",
            "support_pct",
          ],
        ],
        [
          "Reliability",
          [
            "virtual_users",
            "core_down",
            "analytics_down",
            "backup_seconds",
            "restore_seconds",
            "seed",
          ],
        ],
        [
          "Commercial assumptions",
          [
            "paths",
            "months",
            "capital",
            "customers",
            "price",
            "leads",
            "win_bps",
            "churn_bps",
            "slots",
            "fixed",
            "accounts_per_staff",
            "salary",
            "cloud",
            "inference",
            "cac",
            "setup",
          ],
        ],
      ];
      host.innerHTML =
        '<form id="labForm" class="viz"><div class="actions"><label>Starting scenario <select id="labPreset">' +
        Object.keys(presets)
          .map((k) => "<option>" + esc(k) + "</option>")
          .join("") +
        '</select></label><label>Market <select name="size"><option value="Preview">2,000 members · 3 years</option><option value="Practice">20,000 members · 5 years</option></select></label><button class="primary">Run simulation</button></div><p>100 basis points (bps) = 1%. Downtime covers 30 simulated days. Use the offline runner for the billion-claim market and server benchmarks.</p>' +
        groups
          .map(
            ([title, keys]) =>
              "<details><summary>" +
              title +
              '</summary><div class="cm-fields">' +
              keys.map(input).join("") +
              "</div></details>",
          )
          .join("") +
        '</form><p role="status" id="labStatus"></p><div id="labReport"></div>';
      const form = $("labForm"),
        preset = $("labPreset");
      const presetName = (p) =>
        Object.keys(presets).find((n) =>
          Object.keys(fields).every(
            (k) => (presets[n][k] ?? fields[k][0]) === p[k],
          ),
        ) || "Custom";
      preset.add(new Option("Custom", "Custom"));
      preset.lastElementChild.disabled = true;
      form.addEventListener("input", (ev) => {
        if (ev.target.matches("input")) preset.value = "Custom";
      });
      function apply(p) {
        for (const k in fields) form.elements[k].value = p[k] ?? fields[k][0];
        if (p.size) {
          form.elements.size.value = p.size;
          preset.value = presetName(p);
        }
      }
      preset.onchange = () => apply(presets[preset.value]);
      function display(index = 0, compare = index === 0 ? 1 : 0) {
        const r = history[index],
          older = history[compare],
          e = r.engines,
          b = e["Company operations"],
          monthly = b.monthly,
          last = monthly.at(-1),
          m = e["Healthcare market"],
          t = e["Financial forecast"];
        const menu = (i) =>
          history
            .map(
              (h, j) =>
                '<option value="' +
                j +
                '" ' +
                (i === j ? "selected" : "") +
                ">" +
                esc(presetName(h.inputs)) +
                " · " +
                h.inputs.size +
                " · " +
                h.run.slice(0, 8) +
                "</option>",
            )
            .join("");
        const delta = older
          ? Object.keys(r.inputs)
              .filter((k) => older.inputs[k] !== r.inputs[k])
              .map(
                (k) =>
                  (labels[k] || k) +
                  " " +
                  older.inputs[k] +
                  " → " +
                  r.inputs[k],
              )
              .join(" · ")
          : "";
        const clinical = e["Clinical review"],
          control = e.Payers.comparison;
        const assessment =
          clinical.priority == null
            ? ""
            : '<section class="viz"><h2>Clinical review</h2><p>Simulated chart findings only. Every finding still needs a reviewer.</p><dl class="lab-stats">' +
              card("Priority findings", clinical.priority) +
              card(
                "Matched labels",
                clinical.priority_correct + " of " + clinical.priority,
              ) +
              card("Deferred for review", clinical.deferred) +
              card("Chart events", clinical.chart_events) +
              "</dl><details><summary>Longitudinal chart examples</summary>" +
              clinical.examples
                .map(
                  (c) =>
                    "<h3>" +
                    esc(c.member) +
                    " · " +
                    esc(c.target) +
                    "</h3>" +
                    table(
                      ["Date", "Source", "Record"],
                      c.events.map((v) => [
                        v.day,
                        v.kind,
                        v.recorded?.join(", ") ||
                          [v.category, v.direction, v.ref]
                            .filter(Boolean)
                            .join(" · "),
                      ]),
                    ),
                )
                .join("") +
              "</details></section>";
        const comparison = control?.eligibility_pct
          ? '<section class="viz"><h2>Eligibility screening</h2><p>Synthetic mismatch events are associated with higher denial risk. Both models use the same final-year claims.</p>' +
            table(
              [
                "Model",
                "True positives",
                "False positives",
                "Missed",
                "Recall",
              ],
              [control, e.Payers].map((v, i) => [
                i ? "With screening" : "Without screening",
                v.tp,
                v.fp,
                v.fn,
                v.tp + v.fn
                  ? ((100 * v.tp) / (v.tp + v.fn)).toFixed(2) + "%"
                  : "Unavailable",
              ]),
            ) +
            "</section>"
          : "";
        const cycle = e.Payers.cycle,
          shadow = e.Payers.shadow;
        const pct = (v) =>
          v == null ? "Insufficient labels" : (v * 100).toFixed(2) + "%";
        const trial =
          cycle && shadow
            ? '<section class="viz" id="cycleTrial"><h2>Revenue workflow rehearsal</h2><p>' +
              cycle.cases +
              ' synthetic encounters with injected short payments and scripted receipts. Collections assume successful appeals and installment settlement.</p><dl class="lab-stats">' +
              card("Closed", cycle.steps.Closed || 0) +
              card("Held", cycle.steps.Held || 0) +
              card(
                "Simulated recovery",
                money((cycle.steps.recovered || 0) / 100),
              ) +
              card("Proposal impact", money(cycle.totals.delta / 100)) +
              card("Assigned", cycle.assigned) +
              card("Needs staff", cycle.unassigned) +
              '</dl><h3>Pre-filing model · shadow evaluation</h3><p>Scored separately on the final year. Review cases with insufficient evidence.</p><dl class="lab-stats">' +
              card("Recall", pct(shadow.recall)) +
              card("Precision", pct(shadow.precision)) +
              card("Abstained", shadow.abstained) +
              card("Claims", shadow.n.toLocaleString()) +
              "</dl><details><summary>Highest-ranked recovery opportunities</summary>" +
              table(
                ["Case", "Site", "Variance", "Expected contribution", "Owner"],
                cycle.top.map((x) => [
                  x.id,
                  x.site,
                  money(x.gap / 100),
                  money(x.contribution / 100),
                  x.owner || "Unassigned",
                ]),
              ) +
              "</details></section>"
            : "";
        const failed = r.checks.filter((x) => x.status === "Fail");
        const pending = r.checks.filter((x) => x.status === "Untested").length;
        const other = older?.engines["Company operations"].monthly.at(-1);
        $("labReport").innerHTML =
          '<div class="actions"><label>Run <select id="labHistory">' +
          menu(index) +
          "</select></label>" +
          (history.length > 1
            ? '<label>Compare with <select id="labCompare">' +
              menu(compare) +
              "</select></label>"
            : "") +
          '<button id="labReuse">Load inputs</button><button id="labExport">Download JSON</button></div><p>' +
          esc(delta) +
          '</p><dl class="lab-stats">' +
          card("Claims", m.claims.toLocaleString()) +
          card("Day 90 backlog", t.backlog[1]) +
          card("Day 90 net cash", money(t.net_cents[1] / 100)) +
          card(
            "Failed targets",
            r.checks.filter((x) => x.status === "Fail").length,
          ) +
          '</dl><div class="lab-notice"><strong>' +
          pending +
          " checks pending</strong> · " +
          (failed.length
            ? failed
                .map(
                  (x) =>
                    esc(x.name) +
                    " " +
                    esc(fmt(x)) +
                    " (target " +
                    esc(x.target) +
                    ")",
                )
                .join(" · ")
            : "No missed targets in completed checks") +
          "</div>" +
          (other
            ? "<p>Median monthly revenue at the end of each run · " +
              money(last.mrr[1]) +
              " versus " +
              money(other.mrr[1]) +
              " at month " +
              other.month +
              ".</p>"
            : "") +
          '<section class="viz"><h2>Commercial digital twin</h2><p>Month ' +
          last.month +
          " · " +
          b.paths.toLocaleString() +
          ' paths. Outcomes depend on the assumptions above. Capital shortfalls are tracked even when operations continue.</p><dl class="lab-stats">' +
          card("Median monthly revenue", money(last.mrr[1])) +
          card("At $1M in final month", last.target_pct + "%") +
          card("Cash shortfall risk", b.capital_shortfall_pct + "%") +
          card("Median customers", last.customers[1]) +
          "</dl>" +
          plot(monthly) +
          "<p>Teal line shows the median. Shading spans P10–P90. Dashed line marks $1 million per month.</p><details><summary>Monthly operating results</summary>" +
          table(
            [
              "Month",
              "MRR P10",
              "Median",
              "MRR P90",
              "Gross profit",
              "Operating profit",
              "Cash",
              "Staff",
              "Waiting",
              "Support backlog",
            ],
            monthly.map((x) => [
              x.month,
              ...x.mrr.map(money),
              money(x.gross[1]),
              money(x.profit[1]),
              money(x.cash[1]),
              x.staff[1],
              x.waiting[1],
              x.support_backlog[1],
            ]),
          ) +
          '</details></section><section class="viz"><h2>Acceptance checks</h2><p>Pass and fail describe this simulation. Scenario clock values are assumed. The offline benchmark measures latency.</p>' +
          table(
            ["Metric", "Result", "Target", "This run", "Comparison", "Basis"],
            r.checks.map((x, i) => [
              x.name,
              x.status,
              x.target,
              fmt(x),
              older ? fmt(older.checks[i]) : "—",
              x.scope,
            ]),
          ) +
          "</section>" +
          trial +
          comparison +
          assessment +
          '<section class="viz"><h2>Market and agent findings</h2>' +
          table(
            ["Segment", "Claims", "Denied", "Rejected"],
            m.specialties.map((s) => [s.name, s.claims, s.denied, s.rejected]),
          ) +
          table(
            ["Agent", "Status", "Finding"],
            Object.entries(e["Agent evaluation"].agents).map(([k, v]) => [
              k,
              v.status,
              v.summary,
            ]),
          ) +
          "<details><summary>All ten engines · raw results</summary><pre>" +
          esc(JSON.stringify(e, null, 2)) +
          "</pre></details></section>";
        $("labHistory").onchange = (ev) => display(+ev.target.value);
        if ($("labCompare"))
          $("labCompare").onchange = (ev) => display(index, +ev.target.value);
        $("labReuse").onclick = () => {
          apply(r.inputs);
          form.scrollIntoView();
        };
        $("labExport").onclick = () => {
          const url = URL.createObjectURL(
            new Blob([JSON.stringify(r, null, 2)], {
              type: "application/json",
            }),
          );
          const a = document.createElement("a");
          a.href = url;
          a.download = "synthetic-" + r.run.slice(0, 12) + ".json";
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 2000);
        };
      }
      if (history.length) {
        display();
        apply(history[0].inputs);
      }
      form.onsubmit = async (event) => {
        event.preventDefault();
        const button = form.querySelector("button"),
          status = $("labStatus");
        button.disabled = true;
        status.textContent = "Running ten engines…";
        try {
          const data = Object.fromEntries(
            [...new FormData(form)].map(([k, v]) => [
              k,
              k === "size" ? v : Number(v),
            ]),
          );
          const r = await call("/simulation", data);
          if (host !== $("labBody")) return;
          const found = history.findIndex((x) => x.run === r.run);
          if (found >= 0) history.splice(found, 1);
          history.unshift(r);
          history.splice(10);
          display();
          status.textContent = "Simulation complete · " + r.run.slice(0, 8);
        } catch {
          status.textContent = "Simulation failed. Check the inputs and retry.";
        } finally {
          button.disabled = false;
        }
      };
    } catch {
      host.textContent =
        "Simulation history unavailable. Check workspace access.";
    }
  };
})();
