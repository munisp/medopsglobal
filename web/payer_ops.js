(() => {
  const money = (n) =>
    new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: "USD",
    }).format(n / 100);
  const upload =
    '<input name="packet" type="file" required accept=".json" aria-label="Signed JSON">';
  const json = async (f) => {
    try {
      return JSON.parse(await new FormData(f).get("packet").text());
    } catch {
      throw Error("Choose a signed JSON file.");
    }
  };
  const fields = {
    reach_bps: ["Reach (basis points)", 4000],
    success_bps: ["Closure (basis points)", 5000],
    cost_cents: ["Cost per contact (cents)", 1500],
    avoided_cents: ["Avoided cost per closure (cents)", 7000],
  };
  window.showPortfolio = async (page, filters = {}) => {
    const w = $("workspace");
    w.hidden = false;
    w.innerHTML = '<h2>Plan analytics</h2><section id="months"></section>';
    const host = $("months");
    const data = await call(
      "/portfolio?" + new URLSearchParams({ ...filters, page }),
    );
    if (host !== $("months")) return;
    host.innerHTML =
      "<p>Monthly risk, quality and utilization. Scenarios are estimates. Statements never charge a customer.</p>" +
      '<form id="monthFilter"><label>Plan<input name="plan" maxlength="64" value="' +
      esc(filters.plan || "") +
      '"></label><label>Measure<input name="measure" maxlength="64" value="' +
      esc(filters.measure || "") +
      '"></label><label>Month<input name="month" type="month" value="' +
      esc(filters.month || "") +
      '"></label><button>Apply filters</button><button type="button" id="clearFilters">Clear filters</button></form>' +
      '<label>Show metrics<select id="metricView"><option value="all">All metrics</option><option value="quality">Quality and risk</option><option value="finance">Financial</option></select></label>' +
      (data.months.length
        ? ""
        : '<p role="status">No months match this view.</p>') +
      (role === "sponsor"
        ? '<form id="addMonth">' +
          (demo ? "" : upload) +
          "<button>" +
          (demo ? "Use sample month" : "Import signed month") +
          "</button></form>"
        : "") +
      data.months
        .map(
          (
            { report: r, statement: i, ledger: l, fingerprint, corrected },
            index,
          ) => {
            const v = r.totals,
              den = v.met + v.gaps;
            return (
              "<article><h2>" +
              esc([r.month, r.plan, r.measure, r.version].join(" · ")) +
              "</h2><p>" +
              esc(r.classification) +
              (corrected ? " · Corrected" : "") +
              "</p><dl>" +
              [
                ["Enrolled", v.members.toLocaleString()],
                ["Gaps", v.gaps.toLocaleString()],
                [
                  "Met",
                  den
                    ? ((100 * v.met) / den).toFixed(1) + "%"
                    : "No denominator",
                ],
                [
                  "Mean RAF change",
                  ((v.current_raf - v.prior_raf) / (10000 * v.members)).toFixed(
                    4,
                  ),
                ],
                ["Allowed", money(v.allowed_cents)],
                ["Paid", money(v.paid_cents)],
              ]
                .map(
                  ([label, value], n) =>
                    '<div data-category="' +
                    (n >= 4 ? "finance" : "quality") +
                    '"><dt>' +
                    label +
                    "</dt><dd>" +
                    value +
                    "</dd></div>",
                )
                .join("") +
              '</dl><details><summary>Model a gap closure program</summary><form data-op="scenario" data-row="' +
              index +
              '">' +
              Object.entries(fields)
                .map(
                  ([name, [label, value]]) =>
                    "<label>" +
                    label +
                    '<input name="' +
                    name +
                    '" required type="number" min="0" max="' +
                    (name.endsWith("bps") ? 10000 : 100000000) +
                    '" value="' +
                    value +
                    '"></label>',
                )
                .join("") +
              '<button>Run scenario</button></form><p role="status"></p></details>' +
              (!demo && !i && role === "sponsor"
                ? "<details><summary>Correct a signed month</summary><p>Current report digest</p><small>" +
                  esc(fingerprint) +
                  '</small><form data-op="correct" data-row="' +
                  index +
                  '"><label>Signed replacement' +
                  upload +
                  "</label><button>Apply correction</button></form></details>"
                : "") +
              (i
                ? "<p>Approved PMPM statement · " +
                  i.member_months.toLocaleString() +
                  " member months · " +
                  money(i.total_cents) +
                  '</p><button data-print="' +
                  index +
                  '">Download statement</button>' +
                  "<p>" +
                  esc(l.state) +
                  " · Balance " +
                  money(l.balance_cents) +
                  " · " +
                  l.sequence +
                  " postings</p><small>" +
                  esc(l.invoice) +
                  "</small>" +
                  "<p>Bank matches · " +
                  l.bank.matched +
                  " matched · " +
                  l.bank.unmatched +
                  " outstanding · " +
                  money(l.bank.net_cents) +
                  " net · " +
                  money(l.bank.fees_cents) +
                  " fees</p>" +
                  (role === "compliance" && l.bank.unmatched
                    ? '<form data-op="bank" data-row="' +
                      index +
                      '"><label>Signed bank entry' +
                      upload +
                      "</label><button>Match bank entry</button></form>"
                    : "") +
                  (role === "sponsor"
                    ? '<form data-op="post" data-row="' +
                      index +
                      '"><label>Signed settlement event' +
                      upload +
                      "</label><button>Reconcile settlement</button></form>"
                    : "")
                : role === "compliance" && r.classification === "retrospective"
                  ? '<form data-op="approve" data-row="' +
                    index +
                    '"><label>Signed PMPM contract' +
                    upload +
                    "</label><button>Approve monthly statement</button></form>"
                  : "") +
              "</article>"
            );
          },
        )
        .join("") +
      (page ? '<button id="backMonth">Previous</button>' : "") +
      (data.more ? '<button id="moreMonth">Next</button>' : "");
    $("clearFilters").onclick = () => showPortfolio(0).catch(fail);
    $("metricView").onchange = (e) =>
      host.querySelectorAll("[data-category]").forEach((el) => {
        el.hidden =
          e.target.value !== "all" && el.dataset.category !== e.target.value;
      });
    if ($("backMonth"))
      $("backMonth").onclick = () =>
        showPortfolio(page - 1, filters).catch(fail);
    if ($("moreMonth"))
      $("moreMonth").onclick = () =>
        showPortfolio(page + 1, filters).catch(fail);
    host.querySelectorAll("[data-print]").forEach(
      (b) =>
        (b.onclick = () => {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(
            new Blob(
              [JSON.stringify(data.months[b.dataset.print].statement, null, 2)],
              { type: "application/json" },
            ),
          );
          a.download = "iq-statement.json";
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        }),
    );
    host.onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        if (f.id === "monthFilter")
          return await showPortfolio(
            0,
            Object.fromEntries([...new FormData(f)].filter(([k, v]) => v)),
          );
        if (f.id === "addMonth") {
          await call("/portfolio", {
            action: "import",
            packet: demo ? null : await json(f),
          });
          return await showPortfolio(0);
        }
        const { plan, month, measure } = data.months[f.dataset.row].report;
        const p = { plan, month, measure, action: f.dataset.op };
        if (["correct", "bank"].includes(p.action)) {
          if (
            !confirm(
              p.action === "correct"
                ? "Replace the current report and retain its history?"
                : "Match the bank entry to this statement?",
            )
          )
            return;
          await call("/portfolio", { ...p, packet: await json(f) });
          return await showPortfolio(page, filters);
        }
        if (p.action === "post") {
          if (!confirm("Post this signed settlement to the statement?")) return;
          await call("/portfolio", { ...p, packet: await json(f) });
          return await showPortfolio(page, filters);
        }
        if (p.action === "approve") {
          if (!confirm("Approve this month's statement?")) return;
          await call("/portfolio", {
            ...p,
            fingerprint: data.months[f.dataset.row].fingerprint,
            contract: await json(f),
          });
          return await showPortfolio(page, filters);
        }
        const assumptions = Object.fromEntries(
          [...new FormData(f)].map(([k, v]) => [k, Number(v)]),
        );
        const v = await call("/portfolio", { ...p, assumptions });
        f.nextElementSibling.textContent =
          v.contacted +
          " reached · " +
          v.closed +
          " estimated closures · " +
          v.remaining +
          " gaps remaining · " +
          money(v.modeled_net_cents) +
          " modeled net";
      } catch (err) {
        fail(err);
      }
    };
  };
})();
