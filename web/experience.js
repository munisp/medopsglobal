(() => {
  const usd = (v) =>
    (v / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
  const options = (items, chosen) =>
    items
      .map(
        (i) =>
          "<option " +
          (chosen === i ? "selected" : "") +
          ">" +
          esc(i) +
          "</option>",
      )
      .join("");
  const pick = (title, key, items, chosen) =>
    "<label>" +
    title +
    '<select name="' +
    key +
    '">' +
    options(items, chosen) +
    "</select></label>";
  const field = (label, key, type = "text", max = 100) =>
    "<label>" +
    label +
    '<input required type="' +
    type +
    '" name="' +
    key +
    '" maxlength="' +
    max +
    '"></label>';
  const button = (name, op, key = "") =>
    '<button type="button" data-ux="' +
    op +
    '" data-arg="' +
    esc(key) +
    '">' +
    esc(name) +
    "</button>";
  const groups = ["payer", "owner", "specialty", "reason", "status"];
  let started = false,
    source,
    current,
    view = "",
    area,
    query = { group: "payer", measure: "balance", status: "Open", filter: "" },
    reports = [],
    conversation = [],
    loading = false;
  const edit = $("edit");
  function popup(title, content, submit, label = "Save") {
    edit.innerHTML =
      '<form><button type="button" id="dismissEdit">Close</button><h2>' +
      esc(title) +
      "</h2>" +
      content +
      '<p role="alert"></p>' +
      (submit ? '<button class="primary">' + label + "</button>" : "") +
      "</form>";
    $("dismissEdit").onclick = () => edit.close();
    edit.querySelector("form").onsubmit = async (e) => {
      e.preventDefault();
      if (!submit || busy) return;
      busy = true;
      e.submitter.disabled = true;
      try {
        await submit(Object.fromEntries(new FormData(e.target)));
        edit.close();
        dashboard.notice("Saved");
      } catch (err) {
        edit.querySelector("[role=alert]").textContent = err.message;
      } finally {
        busy = false;
        e.submitter.disabled = false;
      }
    };
    edit.showModal();
  }
  function command(op, fields) {
    action = op;
    return sync(fields);
  }
  function preferences() {
    return {
      mode: $("perspective").value,
      group: $("dimension")?.value || layoutPrefs.group || "payer",
      cards: layoutPrefs.cards || [0, 1, 2, 3],
      reports,
    };
  }
  async function save(value) {
    window.layoutPrefs = await call("/layout", value);
    reports = layoutPrefs.reports;
    dashboard.configure(layoutPrefs);
  }
  window.layoutPrefs = {};
  $("custom").onclick = () => {
    const p = preferences();
    popup(
      "Personal dashboard",
      "<p>Choose your starting view and arrange up to four metric cards. Changes apply only to your account.</p>" +
        pick(
          "Default view",
          "mode",
          [...$("perspective").options].map((x) => x.value),
          p.mode,
        ) +
        pick("Group balances by", "group", groups, p.group) +
        [0, 1, 2, 3]
          .map(
            (i) =>
              "<label>Position " +
              (i + 1) +
              '<select name="card' +
              i +
              '"></select></label>',
          )
          .join(""),
      async (f) => {
        const cards = [0, 1, 2, 3]
          .map((i) => f["card" + i])
          .filter((v) => v !== "")
          .map(Number);
        if (!cards.length || new Set(cards).size !== cards.length)
          throw Error("Choose at least one metric and avoid repeats.");
        await save({ ...p, mode: f.mode, group: f.group, cards });
      },
    );
    const names = {
      Revenue: ["Open claims", "Outstanding", "Due within 3 days", "Recovered"],
      Finance: ["Open claims", "Outstanding", "Earned fees", "Billed fees"],
      Clinical: [
        "Open claims",
        "Manual reviews",
        "Due within 3 days",
        state.suite.intelligence ? "Charts" : "Recovered",
      ],
      Operations: [
        "Open claims",
        "Outstanding",
        "Due within 3 days",
        "Follow-ups due",
      ],
      Quality: ["Risk open", "Quality open", "Overdue", "Reviewed"],
    };
    const form = edit.querySelector("form");
    function rename(initial) {
      for (let i = 0; i < 4; i++) {
        const select = form.elements["card" + i];
        const value = initial ? (p.cards[i] ?? "") : select.value;
        select.replaceChildren(
          new Option("Hidden", ""),
          ...names[form.elements.mode.value].map((k, n) => new Option(k, n)),
        );
        select.value = value;
      }
    }
    rename(true);
    form.elements.mode.onchange = () => rename(false);
  };
  function safe() {
    return (
      ["Overview", "Claims", "Alerts", "Sharing"].includes(view) &&
      !document.hidden &&
      !document.querySelector("dialog[open]") &&
      !busy &&
      !document.activeElement.matches("input,textarea,select") &&
      (view !== "Claims" || !!$("save"))
    );
  }
  let lagSince = 0;
  async function update(d) {
    if (!state || loading) return;
    const confirmed = d.observed != null && d.observed >= d.revision;
    $("live").textContent = confirmed ? "Live · Kafka" : "Live · Workspace";
    if (confirmed || d.revision <= state.rev) lagSince = 0;
    if (d.revision <= state.rev) return;
    if (d.broker && !confirmed && !(d.observed > state.rev)) {
      lagSince ||= Date.now();
      if (Date.now() - lagSince < 12000) {
        $("live").textContent = "Waiting for Kafka";
        return;
      }
      $("live").textContent = "Live · Database fallback";
    }
    if (!safe()) {
      $("live").textContent = "Update available · refresh";
      return;
    }
    loading = true;
    try {
      await sync(null, true);
    } catch {
      $("live").textContent = "Refresh needed";
    } finally {
      loading = false;
    }
  }
  function start() {
    started = true;
    call("/layout")
      .then((v) => {
        window.layoutPrefs = v;
        reports = v.reports || [];
        dashboard.configure(v);
        if (view === "Insights") insights();
      })
      .catch(() => dashboard.notice("Personal settings unavailable"));
    if (location.hash === "#alerts") setTimeout(() => switchPage("Alerts"));
    function stream() {
      if (document.hidden || source) return;
      source = new EventSource("/workspace-stream");
      source.onmessage = (e) => update(JSON.parse(e.data));
      source.onerror = () => {
        $("live").textContent = "Reconnecting…";
      };
      source.addEventListener("unavailable", () => {
        source.close();
        source = null;
        $("live").textContent = "Session unavailable · sign in again";
      });
    }
    stream();
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        source?.close();
        source = null;
      } else stream();
    });
    setInterval(async () => {
      if (!document.hidden && source?.readyState !== 1 && navigator.onLine) {
        try {
          await update(await call("/live-revision"));
        } catch {
          $("live").textContent = "Offline";
        }
      }
    }, 15000);
  }
  function reportRows() {
    const data = new Map();
    for (const c of state.suite.claims) {
      if (
        query.status !== "All" &&
        (query.status === "Closed") !== (c.status === "Closed")
      )
        continue;
      const label = c[query.group];
      if (
        query.filter &&
        !label.toLowerCase().includes(query.filter.toLowerCase())
      )
        continue;
      const val =
        query.measure === "count"
          ? 1
          : query.measure === "balance"
            ? c.status === "Closed"
              ? 0
              : c.open
            : query.measure === "fees"
              ? c.fee
              : c.billed;
      data.set(label, (data.get(label) || 0) + val);
    }
    return [...data].sort((a, b) => b[1] - a[1]);
  }
  function table() {
    const rows = reportRows(),
      print = (n) => (query.measure === "count" ? n : usd(n)),
      max = Math.max(1, ...rows.map((r) => Math.abs(r[1])));
    $("reportData").innerHTML =
      "<h2>" +
      esc(query.status + " · " + query.measure + " by " + query.group) +
      "</h2><p>" +
      rows.length +
      " groups · Total " +
      print(rows.reduce((v, r) => v + r[1], 0)) +
      "</p>" +
      rows
        .map(
          ([k, n]) =>
            '<div class="measure">' +
            esc(k) +
            "<strong>" +
            print(n) +
            '</strong><progress aria-label="' +
            esc(k) +
            '" max="' +
            max +
            '" value="' +
            Math.abs(n) +
            '"></progress></div>',
        )
        .join("");
  }
  function insights() {
    const trend = state.experience.trend,
      f = trend.forecast,
      max = Math.max(1, ...trend.months.map((x) => Math.abs(x.net)));
    $("workspace").innerHTML =
      '<label>BUSINESS INTELLIGENCE</label><h1>Insights</h1><div class="graphs"><section class="viz"><h2>Monthly net recoveries</h2><p>Posted payments less reversals · Completed months</p>' +
      (trend.months
        .map(
          (x) =>
            '<div class="month">' +
            esc(x.month) +
            '<progress aria-label="' +
            x.month +
            '" max="' +
            max +
            '" value="' +
            Math.abs(x.net) +
            '"></progress><strong>' +
            usd(x.net) +
            "</strong></div>",
        )
        .join("") || "<p>Waiting for historical postings.</p>") +
      "<p>Month to date · " +
      usd(trend.current) +
      '</p></section><section class="viz"><h2>Current month forecast</h2>' +
      (f
        ? "<h1>" +
          usd(f.estimate) +
          "</h1><p>Three-month moving average for " +
          esc(f.month) +
          ". Mean absolute error " +
          usd(f.mae) +
          " over " +
          f.samples +
          " historical predictions.</p>"
        : "<p>Needs six completed months with postings or reversals in at least four.</p>") +
      '<p>Missing months count as zero after the first posting. Confirm complete source history before using this estimate.</p></section></div><section class="viz"><h2>Analytics assistant</h2><p>Ask about balances, counts, fees and billed amounts. Follow up with a different grouping.</p><div id="conversation" role="log"></div><form id="ask"><input maxlength="300" required aria-label="Analytics question" placeholder="How many open claims by payer?"><button class="primary">Ask</button></form></section><section class="viz"><h2>Report designer</h2><div id="saved">' +
      reports
        .map(
          (r, i) =>
            button(r.name, "load", i) + button("Remove " + r.name, "delete", i),
        )
        .join(" ") +
      '</div><form id="designer">' +
      pick("Group by", "group", groups, query.group) +
      pick(
        "Metric",
        "measure",
        ["balance", "count", "fees", "billed"],
        query.measure,
      ) +
      pick("Status", "status", ["All", "Open", "Closed"], query.status) +
      '<label>Contains<input name="filter" maxlength="100" value="' +
      esc(query.filter) +
      '"></label></form><div class="actions">' +
      button("Save report", "save") +
      button("Download CSV", "csv") +
      '</div><div id="reportData" aria-live="polite"></div></section>';
    $("designer").oninput = () => {
      query = Object.fromEntries(new FormData($("designer")));
      table();
    };
    $("designer").onsubmit = (e) => e.preventDefault();
    $("conversation").innerHTML = conversation
      .map((x) => "<p>" + esc(x) + "</p>")
      .join("");
    $("ask").onsubmit = async (e) => {
      e.preventDefault();
      const question = e.target.querySelector("input").value;
      const b = e.target.querySelector("button");
      b.disabled = true;
      try {
        const answer = await call("/analytics-intent", {
          question,
          previous: query,
        });
        if (view !== "Insights") return;
        query = { ...answer.spec, filter: "" };
        const rows = reportRows(),
          sum = rows.reduce((v, r) => v + r[1], 0),
          format = (n) => (query.measure === "count" ? n : usd(n));
        conversation.push(
          question,
          answer.source +
            " · " +
            query.status +
            " " +
            query.measure +
            " by " +
            query.group +
            " · " +
            format(sum) +
            (rows.length
              ? " · Highest group " +
                rows[0][0] +
                " (" +
                format(rows[0][1]) +
                ")"
              : " · No results"),
        );
        conversation = conversation.slice(-8);
        insights();
        $("ask").querySelector("input").focus();
      } catch {
        dashboard.notice("Ask about a supported metric or grouping.");
      } finally {
        b.disabled = false;
      }
    };
    table();
  }
  const tiles = [
    "AK . . . . . . . . . . ME",
    " . . . . . . . . . VT NH .",
    "WA ID MT ND MN WI . MI . NY MA RI",
    "OR NV WY SD IA IL IN OH PA NJ CT .",
    "CA UT CO NE MO KY WV VA MD DE . .",
    ". AZ NM KS AR TN NC SC DC . . .",
    ". . . OK LA MS AL GA . . . .",
    "HI . . TX . . . . FL . . .",
  ]
    .join(" ")
    .trim()
    .split(/\s+/);
  function map() {
    const plans = state.experience.regions,
      p = plans.find((x) => x.id === area) || plans[0];
    $("workspace").innerHTML =
      "<label>POPULATION HEALTH</label><h1>Provider geography</h1><p>Members are grouped by provider state. Darker tiles indicate at least half the largest state count. Live counts below 11 are suppressed, including small met and unmet groups.</p>";
    if (!p) {
      $("workspace").innerHTML +=
        "<p>Review a cohort in Population to begin.</p>" +
        button("Open Population", "population");
      return;
    }
    area = p.id;
    const counts = new Map(p.counts.map((x) => [x.region, x.members]));
    const max = Math.max(1, ...p.counts.map((x) => x.members || 0));
    const report = state.suite.pathways.find(
      (r) => r.id === area && r.product === "Quality",
    );
    const byState = new Map();
    for (const line of report?.details.current || []) {
      const region = p.mapping[line.provider]?.region || "Unknown";
      const key = JSON.stringify([region, line.measure]);
      const bucket = byState.get(key) || {
        region,
        measure: line.measure,
        eligible: 0,
        met: 0,
      };
      bucket.eligible += line.eligible;
      bucket.met += line.met;
      byState.set(key, bucket);
    }
    const quality = [...byState.values()]
      .filter(
        (r) =>
          r.eligible &&
          (state.demo || (r.met >= 11 && r.eligible - r.met >= 11)),
      )
      .map(
        (r) =>
          '<div class="measure">' +
          esc(r.region + " · " + r.measure) +
          "<strong>" +
          r.met +
          " of " +
          r.eligible +
          ' met</strong><progress aria-label="Met" max="' +
          r.eligible +
          '" value="' +
          r.met +
          '"></progress></div>',
      )
      .join("");

    $("workspace").insertAdjacentHTML(
      "beforeend",
      '<section class="viz"><label>Cohort<select id="planMap">' +
        plans
          .map(
            (x) =>
              '<option value="' +
              esc(x.id) +
              '" ' +
              (x.id === p.id ? "selected" : "") +
              ">" +
              esc(x.name + " · " + x.period) +
              "</option>",
          )
          .join("") +
        '</select></label><div class="tiles">' +
        tiles
          .map((k) =>
            k === "."
              ? "<span></span>"
              : '<button class="' +
                (counts.get(k)
                  ? counts.get(k) >= max / 2
                    ? "dense"
                    : "some"
                  : "") +
                '" data-ux="region" data-arg="' +
                k +
                '">' +
                k +
                "</button>",
          )
          .join("") +
        '</div><div id="place" role="status">Select a state to see the member count.</div>' +
        p.counts
          .map(
            (x) =>
              "<p>" +
              esc(x.region) +
              " · " +
              (x.members ?? "Suppressed") +
              "</p>",
          )
          .join("") +
        button("Map provider", "mapping") +
        "<h2>Measure completion by provider state</h2>" +
        (quality || "<p>Insufficient reportable data.</p>") +
        "</section>",
    );
    $("planMap").onchange = (e) => {
      area = e.target.value;
      map();
    };
  }
  function alerts() {
    const x = state.experience;
    const row = (c, description, tools) =>
      '<div class="suiteRow"><div><strong>' +
      esc(c.name) +
      "</strong><p>" +
      esc(description) +
      "</p></div><div>" +
      button("View claim", "claim", c.id) +
      tools +
      "</div></div>";
    $("workspace").innerHTML =
      "<label>OPERATIONS</label><h1>Alerts & escalations</h1><p>Review upcoming deadlines and route exceptions to a supervisor.</p>" +
      (x.push
        ? button("Enable browser push", "enable") +
          button("Disable browser push", "disable")
        : "<p>Browser push requires an authorized deployment.</p>") +
      "<h2>Escalated</h2>" +
      (x.alerts
        .map((a) =>
          row(
            find(a.claim),
            a.reason +
              " · " +
              a.day +
              " · " +
              (a.owner ? "Acknowledged" : "Needs owner"),
            x.admin
              ? button(
                  a.owner ? "Resolve" : "Acknowledge",
                  a.owner ? "resolve" : "ack",
                  a.claim,
                )
              : "",
          ),
        )
        .join("") || "<p>No open escalations.</p>") +
      "<h2>Filing deadlines</h2>" +
      (state.rows
        .filter((r) => r.urgent)
        .map((r) => row(find(r.id), r.meta, ""))
        .join("") || "<p>No upcoming deadlines.</p>") +
      (x.admin
        ? "<h2>Portal requests</h2>" +
          x.shares
            .filter((g) => g.pending)
            .map((g) =>
              row(
                find(g.claim),
                g.pending,
                button("Record completion", "finish", g.id),
              ),
            )
            .join("")
        : "");
  }
  const find = (id) => state.suite.claims.find((c) => c.id === id);
  function sharing() {
    $("workspace").innerHTML =
      '<label>ACCESS MANAGEMENT</label><h1>External portals</h1><p>Confirm identity and disclosure authority before granting claim access. Each grant expires within 90 days.</p><div class="actions">' +
      ["patient", "provider", "payer"]
        .map(
          (k) => '<a href="/portal.html?role=' + k + '">' + k + " portal ↗</a>",
        )
        .join(" · ") +
      "</div>" +
      button("Grant claim access", "grant") +
      "<h2>Current grants</h2>" +
      state.experience.shares
        .filter((g) => g.valid)
        .map(
          (g) =>
            '<div class="suiteRow"><div>' +
            esc(
              find(g.claim).name +
                " · " +
                g.role +
                " · " +
                g.subject +
                " · Expires " +
                g.expires,
            ) +
            "</div>" +
            button("Revoke", "revoke", g.id) +
            "</div>",
        )
        .join("");
  }
  async function push(enable) {
    const registration = await navigator.serviceWorker.ready;
    let sub = await registration.pushManager.getSubscription();
    if (enable && !sub) {
      if ((await Notification.requestPermission()) !== "granted")
        throw Error("Allow notifications in your browser settings.");
      sub = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: state.experience.push,
      });
    }
    if (sub) {
      await call("/push-device", { subscription: sub.toJSON(), enable });
      if (!enable) await sub.unsubscribe();
    }
    dashboard.notice(
      enable ? "Browser push enabled for seven days" : "Browser push disabled",
    );
  }
  window.experience = {
    safe,
    page(tab) {
      view = tab;
      if (!started) start();
      const x = state.experience;
      $("inbox").textContent =
        "Alerts · " +
        (state.rows.filter((r) => r.urgent).length +
          x.alerts.length +
          x.shares.filter((g) => g.pending).length);
      if (tab === "Insights") insights();
      if (tab === "Advisor") showAdvisor();
      if (tab === "Command") showCommand();
      if (tab === "Lab") showSimulation();
      if (tab === "RevenueOps") showRevenueOps();
      if (tab === "Connections") showInterop();
      if (tab === "Map") map();
      if (tab === "Sharing") sharing();
      if (tab === "Alerts") alerts();
    },
    claim(r) {
      $("panel").insertAdjacentHTML(
        "beforeend",
        '<div class="actions">' +
          button("Claim journey", "journey", r.id) +
          (!state.read_only &&
          r.status !== "Closed" &&
          !state.experience.alerts.some((a) => a.claim === r.id)
            ? button("Escalate", "escalate", r.id)
            : "") +
          "</div>",
      );
    },
  };
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-ux]");
    if (!b) return;
    const op = b.dataset.ux,
      id = b.dataset.arg,
      x = state.experience;
    try {
      if (op === "csv") {
        const quote = (v) =>
          '"' +
          String(v)
            .replace(/^[\s]*[=+@-]/, (m) => "'" + m)
            .replaceAll('"', '""') +
          '"';
        download(
          "MedOps-report.csv",
          [
            [
              query.group,
              query.measure + (query.measure === "count" ? "" : " USD"),
            ],
            ...reportRows().map(([k, v]) => [
              k,
              query.measure === "count" ? v : (v / 100).toFixed(2),
            ]),
          ]
            .map((row) => row.map(quote).join(","))
            .join("\r\n"),
        );
      }
      if (op === "save")
        popup(
          "Save report",
          field("Report name", "name", "text", 50),
          async (f) => {
            await save({
              ...preferences(),
              reports: [...reports, { ...query, name: f.name }],
            });
            insights();
          },
        );
      if (op === "delete")
        popup(
          "Remove this saved report?",
          esc(reports[id].name),
          async () => {
            await save({
              ...preferences(),
              reports: reports.filter((_, i) => i !== Number(id)),
            });
            insights();
          },
          "Remove",
        );
      if (op === "load") {
        query = { ...reports[id] };
        delete query.name;
        insights();
      }
      if (op === "claim") dashboard.open(id);
      if (op === "population") switchPage("Population");
      if (op === "enable" || op === "disable") await push(op === "enable");
      if (op === "escalate")
        popup(
          "Escalate " + find(id).name,
          pick("Reason", "category", [
            "Deadline",
            "Evidence",
            "Payment",
            "Supervisor review",
          ]),
          (f) => command("escalate", { id, ...f }),
        );
      if (op === "ack" || op === "resolve")
        popup(
          op === "ack" ? "Take ownership" : "Resolve escalation",
          op === "ack"
            ? esc(find(id).name)
            : field("Resolution reference", "reference"),
          (f) =>
            command("handle_alert", {
              id,
              ...f,
              decision: op === "ack" ? "Acknowledge" : "Resolve",
            }),
        );
      if (op === "journey") {
        const v = await call("/journey/" + encodeURIComponent(id));
        popup(
          "Claim journey · " + find(id).name,
          "<p>Current status · " +
            esc(find(id).status) +
            '</p><ol class="journey">' +
            v.events
              .map(
                (a) =>
                  "<li><strong>" +
                  esc(a.action.replaceAll("_", " ")) +
                  "</strong><p>" +
                  esc(new Date(a.at).toLocaleString()) +
                  "</p></li>",
              )
              .join("") +
            "</ol>" +
            (!v.events.length ? "<p>No recorded changes yet.</p>" : ""),
        );
      }
      if (op === "grant")
        popup(
          "Authorize disclosure",
          '<label>Claim<select name="id" required>' +
            state.suite.claims
              .map(
                (c) =>
                  '<option value="' +
                  esc(c.id) +
                  '">' +
                  esc(c.name) +
                  "</option>",
              )
              .join("") +
            "</select></label>" +
            pick("Role", "role", ["patient", "provider", "payer"]) +
            field("Verified OIDC subject", "subject", "text", 180) +
            field("Authorization reference", "authorization") +
            field("Expires on", "expires", "date") +
            (state.demo
              ? "<p>Sandbox accounts use demo-patient, demo-provider or demo-payer.</p>"
              : ""),
          (f) => command("share_claim", f),
        );
      if (op === "revoke" || op === "finish") {
        const grant = x.shares.find((g) => g.id === id);
        popup(
          op === "revoke" ? "Revoke access?" : "Complete request",
          op === "revoke"
            ? esc(grant.subject)
            : field("Completion reference", "reference"),
          (f) =>
            command(op === "revoke" ? "revoke_share" : "finish_request", {
              id: grant.claim,
              share: id,
              ...f,
            }),
        );
      }
      const plan = x.regions.find((p) => p.id === area);
      if (op === "mapping")
        popup(
          "Map provider",
          pick("Provider", "provider", plan.providers) +
            pick("State", "region", tiles.filter((k) => k !== ".").sort()) +
            field("Source reference", "source"),
          (f) => command("map_region", { id: area, ...f }),
        );
      if (op === "region") {
        const entry = plan.counts.find((x) => x.region === id);
        $("place").textContent =
          id +
          " · " +
          (entry
            ? entry.members == null
              ? "Suppressed"
              : entry.members + " members"
            : "No mapped members");
      }
    } catch (e) {
      dashboard.notice(e.message);
    }
  });
})();
