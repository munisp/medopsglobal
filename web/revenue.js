(() => {
  const usd = (v) =>
    (v / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
  const table = (heads, rows) =>
    '<div class="lab-scroll" tabindex="0"><table><thead><tr>' +
    heads.map((k) => '<th scope="col">' + esc(k) + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows
      .map(
        (row) =>
          "<tr>" +
          row.map((v) => "<td>" + esc(String(v)) + "</td>").join("") +
          "</tr>",
      )
      .join("") +
    "</tbody></table></div>";
  const stat = (a, b) =>
    "<div><dt>" + esc(a) + "</dt><dd>" + esc(String(b)) + "</dd></div>";
  window.showRevenueOps = async () => {
    $("workspace").innerHTML =
      '<section id="revenueDesk"><h1>Revenue operations</h1><p role="status" id="revStatus">Loading cases…</p><div id="revenueBody"></div></section>';
    const host = $("revenueBody"),
      status = $("revStatus");
    try {
      const result = await call("/revenue");
      if (host !== $("revenueBody")) return;
      status.textContent = result.synthetic
        ? "Sandbox · Use synthetic records only. No external transactions."
        : "Supervised review · Partner acknowledgments required.";
      host.innerHTML =
        '<section class="viz"><h2>Contract and acquisition review</h2><p>Import a portfolio JSON with fee schedules and complete encounters. Amounts are in cents. Unverified differences are potential recoveries.</p><div class="actions"><label>Portfolio file <input id="revFile" type="file" accept="application/json"></label>' +
        (result.synthetic
          ? '<button id="revSample">Analyze example</button>'
          : "") +
        '</div><div id="revOutput"></div></section><section class="viz"><h2>Supervised cases</h2><p>Open a case to review the current evidence and decision. A second reviewer must approve the next step.</p><div class="actions"><label>Case <select id="revSelect"><option value="">Select case</option>' +
        result.cases
          .map(
            (x, i) =>
              '<option value="' +
              i +
              '">' +
              esc(x.id + " · " + x.state) +
              "</option>",
          )
          .join("") +
        '</select></label><button id="revRefresh">Refresh cases</button></div><p>' +
        (result.more
          ? "First 500 cases displayed"
          : result.cases.length + " cases") +
        '</p><div id="revDetail"></div></section>';
      const output = $("revOutput");
      async function analyze(p) {
        output.textContent = "Repricing…";
        try {
          const r = await call("/revenue", {
            op: "portfolio",
            rates: p.rates,
            data: p.data,
          });
          output.innerHTML =
            '<dl class="lab-stats">' +
            stat("Allowed", usd(r.totals.allowed)) +
            stat("Variance", usd(r.totals.gap)) +
            stat("Past deadline", usd(r.totals.expired)) +
            stat("Proposed change", usd(r.totals.delta)) +
            "</dl>" +
            table(
              ["Site", "EHR", "Encounters", "Paid", "Variance", "Change"],
              r.sites.map((s) => [
                s.site,
                s.ehr,
                s.encounters,
                usd(s.paid),
                usd(s.gap),
                usd(s.delta),
              ]),
            ) +
            "<h3>Recovery review</h3>" +
            table(
              ["Case", "Days left", "Contribution", "Action", "Owner"],
              r.queue.map((x) => [
                x.id,
                x.days,
                usd(x.contribution),
                x.action,
                x.owner || "Unassigned",
              ]),
            ) +
            "<details><summary>Payer trends, peers and pilot economics</summary><pre>" +
            esc(
              JSON.stringify(
                {
                  acquisition: r.acquisition,
                  trends: r.payer_trends,
                  peers: r.peer_groups,
                  pilot: r.pilot,
                },
                null,
                2,
              ),
            ) +
            "</pre></details>";
        } catch {
          output.textContent =
            "Review failed. Check contract dates, permissions and input format.";
        }
      }
      $("revFile").onchange = async (e) => {
        try {
          const f = e.target.files[0];
          if (f.size > 2500000) throw Error();
          await analyze(JSON.parse(await f.text()));
        } catch {
          output.textContent = "Choose a valid JSON file up to 2.5 MB.";
        }
      };
      if (result.synthetic)
        $("revSample").onclick = async () =>
          analyze(await call("/revenue-example.json"));
      $("revRefresh").onclick = window.showRevenueOps;
      $("revSelect").onchange = (e) => {
        const s = result.cases[e.target.value],
          d = $("revDetail");
        if (!s) {
          d.innerHTML = "";
          return;
        }
        const plan = s.state === "Plan review";
        d.innerHTML =
          "<h3>" +
          esc(s.state) +
          "</h3><pre>" +
          esc(JSON.stringify(s, null, 2)) +
          "</pre>";
        if (!s.state.endsWith("review")) return;
        d.insertAdjacentHTML(
          "beforeend",
          '<form id="revDecision"><label>Review ticket <input name="ticket" required></label><label>Decision <select name="decision"><option value="return">Place on hold</option><option value="approve">Approve</option></select></label>' +
            (plan
              ? '<label>Consent reference <input name="consent"></label><label>30-day installments <input name="months" type="number" min="1" max="36" value="1"></label>'
              : "") +
            '<label><input required type="checkbox"> I reviewed the source evidence and verified the selected decision, including service delivery or payment terms where applicable.</label><button class="primary">Record decision</button></form>',
        );
        $("revDecision").onsubmit = async (ev) => {
          ev.preventDefault();
          const f = Object.fromEntries(new FormData(ev.target));
          try {
            await call("/revenue", {
              id: s.id,
              rev: s.rev,
              op: f.decision,
              data: {
                ticket: f.ticket,
                verified: true,
                performed: true,
                agreed: true,
                consent: f.consent,
                months: Number(f.months || 1),
              },
            });
            await window.showRevenueOps();
          } catch {
            status.textContent =
              "Decision unavailable. Refresh and verify role, dates, references and independent reviewer.";
          }
        };
      };
    } catch {
      status.textContent =
        "Unavailable. Check Revenue access and the approved route configuration.";
    }
  };
})();
