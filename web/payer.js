const $ = (id) => document.getElementById(id);
let page = 0,
  role = "sponsor",
  demo = false,
  busy = false;
const names = {
  sponsor: "Study sponsor",
  director: "Clinical director",
  reader1: "Reviewer A",
  reader2: "Reviewer B",
  adjudicator: "Adjudicator",
  compliance: "Compliance lead",
};
const esc = (x) =>
  String(x)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const options = (xs) =>
  xs.map((x) => "<option>" + esc(x) + "</option>").join("");
const ticket =
  '<label>Evidence reference<input required name="ticket" pattern="[a-zA-Z0-9_.\\-]{1,64}" placeholder="Reference only"></label>';
function form(action, title, fields = ticket) {
  return (
    '<form data-action="' +
    action +
    '">' +
    fields +
    "<button " +
    (action === "stop" ? 'class="stop"' : "") +
    ">" +
    title +
    "</button></form>"
  );
}
function display(s) {
  const r = s.scope;
  let h =
    "<article><div><h2>" +
    esc(r.plan + " · " + r.target) +
    '</h2><mark class="' +
    (["Held", "Stopped"].includes(s.phase) ? "hold" : "") +
    '">' +
    s.phase +
    "</mark></div><p>" +
    esc([r.segment, r.year, r.product, r.version, r.protocol].join(" · ")) +
    "</p>";
  if (s.restricted) return h + "Assigned to another reviewer.</article>";
  if (s.reads !== undefined) {
    h +=
      "<dl>" +
      [
        ["Members", s.cases],
        ["Chart reads", s.reads + " / " + 2 * s.cases],
        ["Adjudicated", s.resolved],
        ...Object.entries(s.distribution),
      ]
        .map(
          ([k, v]) =>
            "<div><dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>",
        )
        .join("") +
      '</dl><progress aria-label="Completed chart reads" max="' +
      2 * s.cases +
      '" value="' +
      s.reads +
      '"></progress><p>' +
      esc(s.evidence) +
      "</p>";
  }
  if (s.queue?.length) {
    h +=
      "<p>Review the authorized source chart for each member. Record uncertainty if evidence is missing.</p>" +
      form(
        role === "adjudicator" ? "resolve" : "read",
        "Save final reading",
        "<label>Member · " +
          s.queue.length +
          ' remaining<select name="member">' +
          options(s.queue) +
          '</select></label><label>Independent finding<select required name="label"><option value="">Select finding</option>' +
          options(s.labels) +
          "</select></label>" +
          ticket,
      );
  } else if (s.reads === undefined)
    h += "<p>No readings assigned at this stage.</p>";
  const upload =
    '<label>Signed JSON<input type="file" name="packet" accept=".json" required></label>';
  if (s.program) {
    h +=
      "<details><summary>Clinical validation and certification · " +
      s.program.stages.filter((x) => x.result === "verified").length +
      " / " +
      s.program.stages.length +
      " checks</summary><p>" +
      esc(s.id) +
      "</p><p>External filing · " +
      esc(s.program.filing) +
      '</p><div class="table"><table><thead><tr><th>Evidence</th><th>Owner</th><th>Status</th><th>Expires</th></tr></thead><tbody>' +
      s.program.stages
        .map(
          (x) =>
            "<tr><td>" +
            esc(x.stage.replaceAll("_", " ")) +
            "</td><td>" +
            esc(x.owner) +
            "</td><td>" +
            esc(x.result) +
            "</td><td>" +
            esc(x.expires || "—") +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table></div><p>Next review steps</p><ul>" +
      s.program.actions
        .slice(0, 4)
        .map((x) => "<li>" + esc(x) + "</li>")
        .join("") +
      "</ul>";
    if (
      !r.synthetic &&
      role === "compliance" &&
      !["Stopped", "Authorization hold"].includes(s.phase)
    ) {
      h += form("milestone", "Record evidence", upload);
      if (s.phase === "Accepted")
        h += form("receipt", "Reconcile external receipt", upload);
    }
    h += "</details>";
    if (s.followups?.length) {
      h +=
        "<h3>Provider follow-up</h3><p>Clinical sign-off is on hold. Stop and re-enroll if new evidence changes the frozen review.</p>";
      for (const item of s.followups) {
        h +=
          "<p>Task " +
          esc(item.task) +
          " · " +
          esc(item.action) +
          " · " +
          (item.overdue ? "Overdue since " : "Due ") +
          esc(item.due) +
          "</p>";
        if (item.can_review)
          h += form(
            "confirm_provider",
            "Confirm review with no change to findings",
            '<input type="hidden" name="key" value="' +
              esc(item.key) +
              '">' +
              ticket,
          );
      }
    }
    if (s.document_count)
      h +=
        "<p>" +
        s.document_count +
        " linked document versions. Review the original documents in Medplum.</p>";
    if (Object.keys(s.task_status).length)
      h += "<p>Provider tasks · " + esc(JSON.stringify(s.task_status)) + "</p>";
    if (
      !r.synthetic &&
      role === "director" &&
      ["Reading", "Adjudication", "Decision"].includes(s.phase)
    )
      h +=
        "<details><summary>Provider documentation request</summary><p>The first approval creates a Medplum task. Reuse the signed permission to reconcile status.</p>" +
        form("provider", "Send or check task", upload) +
        "</details>";
  }
  if (s.metrics) {
    const m = s.metrics;
    if (m.holds.length)
      h +=
        "<ul>" +
        m.holds.map((v) => "<li>" + esc(v) + "</li>").join("") +
        "</ul>";
    h +=
      "<p>" +
      m.agreed +
      " of " +
      m.cases +
      " paired readings agreed · " +
      m.unresolved +
      ' unresolved</p><div class="table"><table><thead><tr><th>Outcome</th><th>Reference</th><th>Predicted</th><th>Precision lower bound</th><th>Recall lower bound</th></tr></thead><tbody>' +
      m.by_class
        .map(
          (row) =>
            "<tr><td>" +
            esc(row.label) +
            "</td><td>" +
            row.actual +
            "</td><td>" +
            row.predicted +
            "</td><td>" +
            row.precision_lower / 100 +
            "%</td><td>" +
            row.recall_lower / 100 +
            "%</td></tr>",
        )
        .join("") +
      "</tbody></table></div><p>95% Wilson intervals. Zero denominator blocks acceptance. " +
      (m.threshold_met
        ? "Internal thresholds met."
        : "Internal thresholds missed.") +
      " No external certification is implied.</p>";
    if (s.can_export)
      h +=
        '<button data-export>Download aggregate evidence</button><label>Check previously issued evidence<input data-verify type="file" accept=".json"></label>';
  }
  if (role === "director" && s.phase !== "Stopped") {
    if (s.phase === "Protocol") h += form("approve", "Approve protocol");
    if (s.phase === "Decision" && !s.followups?.length)
      h += form("accept", "Record clinical sign-off");
    h += form("stop", "Stop study");
  }
  if (
    r.baseline &&
    ["sponsor", "compliance"].includes(role) &&
    s.phase === "Accepted"
  ) {
    h +=
      "<details><summary>Pilot performance</summary>" +
      form("pilot", "Compare with payer baseline", upload) +
      '<p role="status" data-pilot></p></details>';
  }
  if (role === "compliance" && s.phase === "Accepted") {
    h +=
      "<details><summary>Independent replication</summary>" +
      form(
        "replicate",
        "Compare studies",
        '<label>Second accepted study ID<input name="replica" required pattern="[a-f0-9]{64}"></label>',
      ) +
      '<div role="status" data-comparison></div></details>';
  }
  if (role === "compliance" && s.phase === "Accepted")
    h += form(
      "evidence",
      "Verify packet",
      '<label>Signed evidence packet<input type="file" required name="packet" accept=".json"></label>',
    );
  return h + "</article>";
}
function call(path, body) {
  return api(body, path);
}
async function api(body, path) {
  const response = await fetch(path || "/studies?page=" + page, {
    method: body ? "POST" : "GET",
    headers: {
      "Content-Type": "application/json",
      ...(demo ? { "X-Demo-Role": role } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401) {
    location.assign("/login");
    throw Error("Sign in required.");
  }
  if (!response.ok)
    throw Error(
      response.status === 409
        ? "Study changed or already exists. Refresh before continuing."
        : "Check your access, protocol, evidence and required fields.",
    );
  return response.json();
}
function fail(e) {
  $("alert").textContent = e.message;
}
async function load() {
  const d = await api();
  demo = d.demo;
  role = d.role;
  $("workspace").hidden = true;
  $("workspace").replaceChildren();
  $("tools").innerHTML = ["director", "compliance", "sponsor"].includes(role)
    ? '<button id="portfolio">Plan analytics</button> <button id="openLab">Simulation Lab</button>'
    : "";
  if ($("openLab")) {
    const start = document.createElement("button");
    start.textContent = "Try a risk evaluation";
    start.onclick = riskStart;
    $("tools").prepend(start);
    $("openLab").onclick = () => {
      $("workspace").hidden = false;
      window.showSimulation();
    };
    $("portfolio").onclick = () => window.showPortfolio(0).catch(fail);
  }

  $("profile").innerHTML = demo
    ? '<select aria-label="Training role">' +
      Object.entries(names)
        .map(
          ([v, n]) =>
            '<option value="' +
            v +
            '" ' +
            (role === v ? "selected" : "") +
            ">" +
            n +
            "</option>",
        )
        .join("") +
      "</select>"
    : names[role] + ' <button id="logout">Sign out</button>';
  if (demo)
    $("profile").firstChild.onchange = (e) => {
      role = e.target.value;
      load().catch(fail);
    };
  else
    $("logout").onclick = async () => {
      await fetch("/logout", { method: "POST" });
      location.replace("/login");
    };
  $("context").textContent = demo
    ? "Synthetic training · Switch roles to rehearse the review. Training cannot authorize release."
    : d.tenant + " · Retrospective review only";
  $("controls").innerHTML =
    role !== "sponsor"
      ? ""
      : demo
        ? form("open", "Load training cohort", "") +
          form(
            "open",
            "Open fictional risk study",
            '<input type="hidden" name="product" value="Risk">',
          )
        : "<details><summary>Start a validation study</summary><p>Use an approved pseudonymous plan cohort. Minimum 300 records and 50 per reference class. Agreement and per-class precision and recall lower bounds must reach 90%. Any unresolved outcome blocks acceptance.</p>" +
          form(
            "open",
            "Freeze cohort",
            '<label>Product<select name="product">' +
              options(["Quality", "Risk"]) +
              '</select></label><label>Measure or prior category<input name="target" required></label><label>Protocol ID<input name="protocol" required></label><label>Plan cohort<input type="file" name="cohort" required accept=".json"></label><label>Signed data origin<input type="file" name="provenance" required accept=".json"></label><label>Approved roster<input type="file" name="roster" required accept=".json"></label><label>Signed intake authorization<input type="file" name="authorization" required accept=".json"></label>',
          ) +
          "</details>";
  $("studies").innerHTML =
    d.studies.map(display).join("") || "<p>No studies on this page.</p>";
  document.querySelectorAll("#studies article").forEach((a, i) => {
    const s = d.studies[i];
    a.querySelectorAll("form").forEach((f) => {
      f.dataset.id = s.id;
      f.dataset.revision = s.revision;
    });
    const b = a.querySelector("[data-export]");
    if (b) {
      const check = async (operation, document) =>
        api(
          { operation, id: s.id, revision: s.revision, document },
          "/reports",
        );
      const stale = async () => {
        $("studies").replaceChildren();
        $("alert").textContent =
          "Evidence unavailable or out of date. Review the current authorization.";
        await load().catch(fail);
      };
      b.onclick = async () => {
        b.disabled = true;
        try {
          const issued = await check("issue");
          if (!b.isConnected) return;
          const link = document.createElement("a");
          link.href = URL.createObjectURL(
            new Blob([JSON.stringify(issued, null, 2)], {
              type: "application/json",
            }),
          );
          link.download = "iq-" + s.id.slice(0, 12) + ".json";
          link.click();
          setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        } catch {
          await stale();
        } finally {
          b.disabled = false;
        }
      };
      a.querySelector("[data-verify]").onchange = async (e) => {
        try {
          const result = await check(
            "verify",
            JSON.parse(await e.target.files[0].text()),
          );
          if (result.valid)
            $("alert").textContent =
              "Verified against the current study. Retrospective use only.";
        } catch {
          await stale();
        }
      };
    }
  });
  $("pages").innerHTML =
    (page ? '<button data-delta="-1">Previous</button>' : "") +
    '<button data-delta="0">Refresh</button>' +
    (d.more ? '<button data-delta="1">Next</button>' : "");
}
$("pages").onclick = (e) => {
  if (e.target.dataset.delta) {
    page += Number(e.target.dataset.delta);
    load().catch(fail);
  }
};
document.onsubmit = async (e) => {
  if (!e.target.dataset.action) return;
  e.preventDefault();
  if (busy) return;
  const f = e.target;
  const p = {
    ...Object.fromEntries(new FormData(f)),
    action: f.dataset.action,
    id: f.dataset.id,
    revision: Number(f.dataset.revision),
  };
  if (p.action !== "open" && !confirm("Record this decision permanently?"))
    return;
  busy = true;
  try {
    for (const field of [
      "cohort",
      "packet",
      "authorization",
      "roster",
      "provenance",
    ])
      if (p[field]) {
        try {
          p[field] = JSON.parse(await p[field].text());
        } catch {
          throw Error("Select a valid JSON file.");
        }
      }
    if (p.action === "pilot") {
      const out = f.parentElement.querySelector("[data-pilot]");
      out.replaceChildren();
      const r = await api(p, "/pilot");
      out.textContent =
        r.cases +
        " cases · " +
        r.baseline_errors +
        " baseline errors · " +
        r.iq_errors +
        " IQ errors · " +
        r.corrected +
        " corrected · " +
        r.introduced +
        " introduced · " +
        r.both_wrong +
        " wrong in both. Review hours saved " +
        (r.review_seconds_saved / 3600).toFixed(2) +
        ". Estimated net after pilot fee " +
        (r.estimated_net_cents / 100).toLocaleString("en-US", {
          style: "currency",
          currency: "USD",
        }) +
        ". Retrospective estimate only.";
      return;
    }
    if (p.action === "replicate") {
      const out = f.parentElement.querySelector("[data-comparison]");
      out.replaceChildren();
      const result = await api(p, "/replication");
      out.textContent =
        "Retrospective only. " +
        result.cohorts
          .map(
            (c, i) =>
              (i ? "Replication" : "Primary") +
              " · " +
              c.cases +
              " cases · pending checks " +
              (c.pending.join(", ") || "none"),
          )
          .join(". ") +
        ". Change in lower confidence bounds (basis points) · " +
        result.changes
          .map(
            (x) =>
              x.label +
              " precision " +
              x.precision_lower_change_bps +
              ", recall " +
              x.recall_lower_change_bps,
          )
          .join(" · ");
      return;
    }
    await api(p);
    $("alert").textContent = "";
    await load();
  } catch (err) {
    fail(err);
  } finally {
    busy = false;
  }
};
load().catch(fail);

function riskStart() {
  const panel = $("workspace");
  panel.hidden = false;
  panel.innerHTML =
    '<article><h2>Independent risk review</h2><p>Use fictional cases to see what an evaluation could reveal. No member data needed. Reviewers and outcomes are simulated. All numbers below are assumptions.</p><form id="riskPlan">' +
    [
      ["cases", "Charts (300–1,000)", 300, 300, 1000],
      ["minutes", "Current minutes per chart", 15, 1, 240],
      ["assisted", "Assisted minutes per chart", 12, 1, 240],
      ["rate", "Loaded hourly cost ($)", 65, 1, 1000],
      ["fee", "Evaluation cost ($)", 25000, 0, 1000000],
    ]
      .map(
        ([name, label, v, min, max]) =>
          "<label>" +
          label +
          '<input name="' +
          name +
          '" type="number" required min="' +
          min +
          '" max="' +
          max +
          '" value="' +
          v +
          '"></label>',
      )
      .join("") +
    '<button>Compare scenarios</button></form><section id="illustration" aria-live="polite"></section></article>';
  const f = $("riskPlan");
  let sequence = 0;
  f.oninput = () => {
    sequence++;
    $("illustration").textContent = "Inputs changed. Compare again.";
  };
  f.onsubmit = async (e) => {
    e.preventDefault();
    const id = ++sequence;
    const out = $("illustration");
    out.textContent = "Computing fictional scenario…";
    try {
      const inputs = Object.fromEntries(
        [...new FormData(f)].map(([k, v]) => [k, Number(v)]),
      );
      const r = await api(inputs, "/risk-preview");
      if (id !== sequence || !out.isConnected) return;
      const money = (r.net_labor_cents / 100).toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
      });
      out.innerHTML =
        "<h3>Fictional comparison · no release authority</h3><dl>" +
        [
          ["Cases compared", r.inputs.cases],
          ["Errors corrected", r.corrected],
          ["New errors", r.introduced],
          ["Both incorrect", r.both_wrong],
          ["Minutes saved", r.comparison.minutes_difference],
          ["Labor value less fee", money],
        ]
          .map(
            ([name, v]) =>
              "<div><dt>" + name + "</dt><dd>" + esc(v) + "</dd></div>",
          )
          .join("") +
        "</dl><p>Corrections and new errors use invented labels. Labor value excludes implementation, adjudication and other overhead. No payment uplift is assumed.</p><h3>Next steps for the sponsor</h3><ol>" +
        r.next_steps.map((x) => "<li>" + esc(x) + "</li>").join("") +
        '</ol><button id="brief">Download executive brief</button>';
      $("brief").onclick = () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob(
            [
              "MedOps IQ | Independent review planning\n" +
                r.notice +
                "\n\n" +
                f.innerText +
                "\n" +
                Object.entries(inputs)
                  .map(([k, v]) => k + " = " + v)
                  .join("\n") +
                "\n\n" +
                out.innerText.split("Download executive brief")[0],
            ],
            { type: "text/plain" },
          ),
        );
        a.download = "MedOps-IQ-fictional-review.txt";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      };
    } catch (e) {
      out.textContent = e.message;
    }
  };
  f.requestSubmit();
}
