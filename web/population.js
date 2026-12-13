(() => {
  const percent = (n) => (n == null ? "Unavailable" : n + "%");
  function bar(label, n, max, kind = "") {
    return (
      '<div class="pi-bar ' +
      kind +
      '"><span>' +
      esc(label) +
      '</span><progress aria-label="' +
      esc(label) +
      '" value="' +
      Number(n) +
      '" max="' +
      Math.max(1, max) +
      '"></progress><strong>' +
      esc(n) +
      "</strong></div>"
    );
  }
  function group(title, description, body) {
    return (
      '<details class="pi-group"><summary>' +
      esc(title) +
      "</summary><p>" +
      esc(description) +
      "</p>" +
      body +
      "</details>"
    );
  }
  window.populationPanel = (panel, { btn, row, metrics, usd }) => {
    const intel = panel.details.intelligence;
    if (!intel) return btn("pi_import", panel.id);
    const d = intel.result;
    const top = Math.max(d.expected, d.prior, d.observed);
    const categories = d.prevalence
      .map((v) =>
        row(
          v.category,
          v.observed +
            " observed · " +
            v.expected +
            " expected · estimated range " +
            v.low +
            " to " +
            v.high,
          "",
          v.direction,
        ),
      )
      .join("");
    const bias = ["Provider", "Network", "Coder", "Observation"]
      .map(
        (f) =>
          "<h3>" +
          f +
          "</h3>" +
          d.variation
            .filter((v) => v.factor === f)
            .map(
              (v) =>
                bar(
                  v.group + " · " + v.n + " members",
                  v.ratio,
                  Math.max(150, v.ratio),
                ) +
                "<p>" +
                v.observed +
                " observed / " +
                v.expected +
                " expected</p>",
            )
            .join(""),
      )
      .join("");
    const graph = d.prevalence
      .map(({ category }) =>
        group(
          category,
          "Directed associations from the reference population. Percentages show target occurrence given each source.",
          d.graph
            .filter((v) => v.target === category)
            .sort((a, b) => b.positive / b.n - a.positive / a.n)
            .map((v) =>
              bar(
                v.source + " · n=" + v.n,
                Math.round((1000 * v.positive) / v.n) / 10,
                100,
              ),
            )
            .join(""),
        ),
      )
      .join("");
    return (
      '<section class="pi-panel"><div class="pi-label">' +
      (d.synthetic ? "SYNTHETIC · TRAINING ONLY" : "REVIEW ONLY") +
      " / " +
      esc(d.reference) +
      " · " +
      d.reference_size.toLocaleString() +
      " reference members</div><h2>Population intelligence</h2><p>Same recaptured categories, two denominators. Population estimates are uncertain and cannot establish a diagnosis.</p>" +
      metrics({
        "Historical recapture": percent(d.recapture_rate),
        "Population progress": percent(d.population_progress),
        "Chart retrievals": d.retrievals,
        "Estimated review cost": usd(d.cost),
      }) +
      '<div class="pi-compare">' +
      bar("Expected", d.expected, top) +
      bar("Prior year", d.prior, top, "prior") +
      bar("Current year", d.observed, top, "current") +
      bar("Recaptured", d.recaptured, top, "current") +
      "</div>" +
      group(
        "Category prevalence",
        "Observed counts compared with approximate 95% prediction ranges. Investigate both directions.",
        categories,
      ) +
      group(
        "Variation by provider, network, coder and visits",
        "Observed counts as a percentage of expected after stratum adjustment. Groups below 11 members are hidden. Variation alone does not establish bias.",
        bias,
      ) +
      group(
        "Explore " + d.graph.length + " reference relationships",
        "Select a target to explore its neighbors. Counts describe association only.",
        graph,
      ) +
      group(
        "Calibration and model evidence",
        "Held-out member and category pairs. Lower Brier scores indicate smaller errors.",
        metrics({
          Pairs: d.validation.pairs,
          Brier: d.validation.brier,
          Baseline: d.validation.baseline_brier,
          "Top 10% yield": percent(d.validation.top_decile_precision),
        }) +
          d.validation.calibration
            .map((v) =>
              row(
                "Band " + v.bin + " · " + v.n + " pairs",
                v.predicted + "% predicted · " + v.observed + "% observed",
              ),
            )
            .join("") +
          "<p>Reference digest " +
          esc(d.model) +
          "</p>",
      ) +
      group(
        "RAF sensitivity",
        "Blend supplied V24 and V28 values, then apply a hypothetical percentage change. No suspected category enters any score.",
        btn("pi_simulate", panel.id) +
          intel.scenarios
            .map((v) =>
              row(
                v.day + " · " + v.blend + "% V28 · " + v.stress + "% stress",
                v.base + " to " + v.scenario,
              ),
            )
            .join(""),
      ) +
      (d.guard
        ? "<h3>Prediction monitoring</h3><p>Route · " +
          esc(d.guard.mode) +
          " · Supporting signals per member " +
          esc(String(d.guard.evidence_per_member)) +
          " · Ratio to reference " +
          esc(String(d.guard.density_ratio ?? "unavailable")) +
          "</p>"
        : "") +
      "<h3>Directed review</h3><p>" +
      d.queue.length +
      " of " +
      d.eligible +
      " signals selected. Check contradictory records first, then review by estimated yield per retrieval cost. No automatic contact or submission.</p></section>"
    );
  };
  window.populationCase = (panel, task, key, { row, btn, usd }) => {
    const { result, referrals } = panel.details.intelligence;
    const v = task.signal,
      t = result.timelines[task.member],
      r = referrals[task.id];
    const tools =
      '<button data-piguide="' +
      esc(key) +
      '">Evidence assistant</button>' +
      btn("iq_link", panel.id) +
      (r && !r.closure
        ? btn("pi_close", key)
        : !r &&
            !task.suppressed &&
            task.kind === "Discovery" &&
            task.state === "Reviewed" &&
            ["Evidence confirmed", "Unable to verify"].includes(task.result)
          ? btn("pi_refer", key)
          : "");
    return (
      '<div class="pi-case">' +
      row(
        v.conflict
          ? "Contradictory chart signal"
          : percent(Math.round(v.probability * 100)) +
              " estimated review probability",
        usd(v.cost) +
          " per chart · " +
          (v.prior_years.length
            ? "Earlier records in " + v.prior_years.join(", ")
            : "No supplied historical match") +
          " · " +
          (v.route === "claims"
            ? "Claims-only estimate. Verify in the chart."
            : v.links.map((l) => l.node + " ×" + l.lift).join(" · ")),
        tools,
        r?.state || "",
      ) +
      group(
        "Member timeline and sources",
        t.visits +
          " visits in " +
          t.months +
          " enrolled months. Verify primary records.",
        t.history
          .map((h) =>
            row(
              h.year + " · RAF " + h.raf / 10000,
              h.categories.join(", ") || "No categories recorded",
            ),
          )
          .join("") +
          row(
            "Current · V28 " + t.raf.V28 / 10000,
            t.current.join(", ") || "No categories recorded",
          ) +
          t.signals
            .slice()
            .sort((a, b) => a.day.localeCompare(b.day))
            .map((s) =>
              row(
                s.day + " · " + s.source + " · " + s.ref,
                s.target + " · " + s.direction,
              ),
            )
            .join(""),
      ) +
      "</div>"
    );
  };
  $("workspace").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-piguide]");
    if (!b) return;
    const [id, task] = b.dataset.piguide.split("|");
    b.disabled = true;
    try {
      const result = await call("/population-guide", {
        id,
        task,
        rev: state.rev,
      });
      if (!b.isConnected) return;
      const signal = state.suite.pathways
        .find((p) => p.id === id && p.product === "Risk")
        .tasks.find((t) => t.id === task).signal;
      const sources = signal.evidence
        .map(
          (e) =>
            "<li>" +
            esc([e.day, e.source, e.ref, e.direction].join(" · ")) +
            "</li>",
        )
        .join("");
      const dlg = $("edit");
      dlg.innerHTML =
        '<button id="dismissEdit">Close</button><h2>Evidence assistant</h2><p>' +
        esc(result.source) +
        "</p><ol>" +
        result.steps.map((x) => "<li>" + esc(x) + "</li>").join("") +
        "</ol>" +
        "<h3>Source references for " +
        esc(signal.target) +
        "</h3>" +
        (sources
          ? "<ul>" + sources + "</ul>"
          : "<p>Association only. No direct source references were supplied.</p>") +
        (signal.conflict
          ? "<p>Evidence conflicts. Resolve discrepancies with a reviewer.</p>"
          : "") +
        result.votes
          .map((v) => "<p>" + esc(v.provider + " · " + v.state) + "</p>")
          .join("") +
        "<p>Review the member timeline and original records before any decision.</p>";
      $("dismissEdit").onclick = () => dlg.close();
      dlg.showModal();
    } catch {
      dashboard.notice("Refresh and check review access.");
    } finally {
      b.disabled = false;
    }
  });
})();
