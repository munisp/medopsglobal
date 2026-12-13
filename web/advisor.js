(() => {
  const money = (n) =>
    (n / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
  const card = (title, value, help) =>
    '<section class="viz"><h2>' +
    esc(title) +
    '</h2><strong class="major">' +
    esc(value) +
    "</strong><p>" +
    esc(help) +
    "</p></section>";
  const link = (r) =>
    '<button data-case="' + esc(r.id) + '">' + esc(r.name) + " · Open</button>";
  function results(d) {
    const forecast = d.forecast;
    let html =
      '<div class="graphs">' +
      (forecast
        ? card(
            "Forecast candidate",
            money(forecast.estimate),
            forecast.method +
              " · Holdout error " +
              money(forecast.mae) +
              " vs " +
              money(forecast.baseline) +
              " for the three-month baseline. " +
              forecast.holdout +
              " periods.",
          )
        : card(
            "Forecast comparison",
            "Awaiting history",
            "Requires postings in 12 consecutive complete months.",
          )) +
      card(
        "Denial mix",
        d.shifts.length
          ? d.shifts.length + " shifts"
          : Math.min(d.recent, d.prior) < 30
            ? "Awaiting history"
            : "No shift flagged",
        d.recent +
          " new claims in the last 30 days vs " +
          d.prior +
          " in the previous 30. At least 30 in each period required.",
      ) +
      "</div>";
    if (d.shifts.length)
      html +=
        '<div class="viz">' +
        d.shifts
          .map(
            (r) =>
              "<p>" +
              esc(r.reason) +
              " · " +
              r.change +
              " percentage points</p>",
          )
          .join("") +
        "</div>";
    html +=
      '<section class="viz"><h2>Recovery review queue</h2><p>' +
      d.rows.length +
      " of " +
      d.size +
      " open claims · Urgent deadlines first. Select a claim to review the source or request a checklist.</p>";
    html += d.evaluation
      ? "<p>90-day estimates · " +
        d.evaluation.holdout +
        " validation cases. Payment time is conditional on receipt. No automatic posting.</p>"
      : "<p>Predictions require an approved tenant model. Statistical checks are available independently.</p>";
    html +=
      '<div class="actions">' +
      ["All", "Flagged", "Due soon"]
        .map((k) => '<button data-show="' + k + '">' + k + "</button>")
        .join("") +
      '</div><div id="adviceList"></div></section>';
    html +=
      '<section class="viz"><h2>Workload balancing</h2><p>Redistribute review points while holding urgent assignments fixed. Verify staff capacity and qualifications before reassigning.</p>';
    for (const [name, n] of Object.entries(d.before).slice(0, 30))
      html +=
        "<p>" + esc(name) + " · " + n + " → " + d.after[name] + " points</p>";
    html +=
      d.moves
        .map(
          (r) =>
            '<div class="suiteRow">' +
            link(r) +
            "<span>Consider " +
            esc(r.target) +
            "</span></div>",
        )
        .join("") || "<p>No proposed changes.</p>";
    html += "</section>";
    if (d.geography) {
      const geo = d.geography;
      html +=
        '<section class="viz"><h2>Residential access</h2><p>' +
        geo.remote +
        " members in reported cells beyond " +
        geo.threshold +
        " km from the closest site. Approximate straight-line distance from the cell center.</p>";
      html +=
        geo.cells
          .slice(0, 100)
          .map(
            (c) =>
              '<div class="measure">Grid ' +
              c.lat +
              "°, " +
              c.lon +
              "° · " +
              c.members +
              " members<strong>" +
              c.km +
              ' km</strong><progress aria-label="Distance" value="' +
              c.km +
              '" max="' +
              Math.max(1, geo.cells[0].km) +
              '"></progress></div>',
          )
          .join("") + "</section>";
    }
    $("analysis").innerHTML = html;
    function render(filter) {
      $("adviceList").innerHTML =
        d.rows
          .filter(
            (r) =>
              filter === "All" ||
              (filter === "Flagged" ? r.flags.length : r.deadline <= 3),
          )
          .map(
            (r) =>
              '<div class="suiteRow"><div>' +
              link(r) +
              "<p>" +
              esc(r.owner) +
              " · " +
              (r.deadline < 0
                ? -r.deadline + " days overdue"
                : r.deadline + " days left") +
              '</p><span class="warn">' +
              esc(r.flags.join(" · ")) +
              "</span>" +
              (r.chance != null
                ? "<p>Payment likelihood " +
                  r.chance +
                  "% · Expected recovery " +
                  money(r.cents) +
                  " · " +
                  r.days +
                  " days to next receipt</p>"
                : "") +
              "</div>" +
              (!state.read_only
                ? '<button data-guide="' +
                  esc(r.id) +
                  '">Evidence checklist</button>'
                : "") +
              "</div>",
          )
          .join("") || "<p>No matches in this queue.</p>";
    }
    render("All");
    $("analysis").onclick = async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.show) render(b.dataset.show);
      if (b.dataset.case) dashboard.open(b.dataset.case);
      if (!b.dataset.guide) return;
      b.disabled = true;
      b.textContent = "Reviewing…";
      try {
        const plan = await call("/evidence-plan", { id: b.dataset.guide });
        const dialog = $("edit");
        dialog.innerHTML =
          '<button id="dismissEdit">Close</button><h2>Evidence checklist</h2><p>' +
          esc(plan.method) +
          "</p><ol>" +
          plan.order.map((x) => "<li>" + esc(x) + "</li>").join("") +
          "</ol>" +
          plan.votes
            .map((x) => "<p>" + esc(x.provider + " · " + x.state) + "</p>")
            .join("") +
          "<p>Confirm the current payer requirements before action.</p>";
        $("dismissEdit").onclick = () => dialog.close();
        dialog.showModal();
      } catch {
        dashboard.notice("Checklist unavailable. Review the source claim.");
      } finally {
        b.disabled = false;
        b.textContent = "Evidence checklist";
      }
    };
  }
  window.showAdvisor = async () => {
    $("workspace").innerHTML =
      '<label>DECISION SUPPORT</label><h1>Recovery intelligence</h1><p>Operational suggestions for staff review. Results reflect the last workspace snapshot.</p><div id="analysis" role="status">Calculating…</div>';
    const target = $("analysis");
    try {
      const data = await call("/decision-support");
      if (target !== $("analysis")) return;
      if (data.rev !== state.rev) {
        target.textContent = "Refresh before reviewing changes.";
        return;
      }
      results(data);
    } catch {
      target.textContent =
        "Analysis unavailable. Check subscription and deployment settings.";
    }
  };
})();
