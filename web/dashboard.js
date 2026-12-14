(() => {
  const groups = {
    Workspace: [
      "Overview",
      "Insights",
      "Advisor",
      "Command",
      "Lab",
      "RevenueOps",
      "Alerts",
      "Claims",
      "Recover",
      "Audit",
      "Prevent",
    ],
    "Clinical & quality": [
      "Specialties",
      "IQ",
      "Charts",
      "Population",
      "Map",
      "Risk",
      "Quality",
    ],
    Management: [
      "Benchmarks",
      "Fees",
      "Practice",
      "Sharing",
      "Executive",
      "Reviews",
      "Outreach",
      "Reliability",
      "Connections",
    ],
  };
  const paths = {
    Overview: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    Claims: "M5 3h10l4 4v14H5zM9 11h6m-6 4h5M14 3v5h5",
    Recover:
      "M5 6a9 9 0 1 1-2 9M5 2v5h5M14 9h-3a1.5 1.5 0 0 0 0 3h2a1.5 1.5 0 0 1 0 3h-3m2-8v2m0 6v2",
    Audit: "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M7 10l2 2 4-4",
    Prevent: "M12 2l8 3v6q0 6-8 11-8-5-8-11V5zM8 11l3 3 5-5",
    Specialties: "M9 3h6v6h6v6h-6v6H9v-6H3V9h6z",
    IQ: "M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z",
    Population:
      "M2 20v-2a6 5 0 0 1 12 0v2M12 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 4q6 3 0 7m1 3q5 0 5 6",
    Charts: "M3 5h7l2 3h9v12H3zM9 14h6m-3-3v6",
    Risk: "M12 3L2 21h20zM12 10v4m0 3v.5",
    Quality: "M19 9A7 7 0 1 1 5 9a7 7 0 1 1 14 0M8 15v7l4-3 4 3v-7M9 9l2 2 4-4",
    Benchmarks: "M4 20V10m6 10V4m6 16V8m5 12V5",
    Fees: "M3 6h18v13H3zM3 10h18M7 15h4",
    Practice: "M5 21V3h14v18M9 7h1m4 0h1M9 11h1m4 0h1m-4 10v-6h4v6M2 21h20",
    Reviews: "M3 4h18v16H3zM7 12l3 3 7-7",
    Executive: "M3 21V3M3 21h18M7 17v-5M12 17V8M17 17V4",
    Outreach: "M2 5h20v14H2zM3 6l9 7 9-7",
    Reliability: "M2 12h5l3-8 4 16 3-8h5",
    Connections:
      "M9 15l6-6M7 10l-3 3a5 5 0 0 0 7 7l3-3M10 7l3-3a5 5 0 0 1 7 7l-3 3",
    Command:"M3 4h18v13H3zM7 13l3-4 3 2 4-5M12 17v4M8 21h8",
    RevenueOps:"M3 3v18h18M6 15l5-5 4 3 6-8",
    Lab:"M9 3h6M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8",
    Advisor: "M3 20h18M5 16l5-7 4 3 6-9M5 5h1m12 12h1",
    Alerts: "M5 17h14l-2-4V9a5 5 0 0 0-10 0v4zM10 20h4",
    Insights: "M3 20h18M4 16l5-6 4 3 7-9m-6 0h6v6",
    Map: "M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15m6-12v15",
    Sharing: "M4 5h16v14H4zM7 9h4m-4 4h10",
    clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
    search: "M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
    arrow: "M4 12h16m-6-6 6 6-6 6",
    more: "M4 6h16M4 12h16M4 18h16",
  };
  const icon = (name) =>
    '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    paths[name] +
    '"/></svg>';
  const money = (n) =>
    (n / 100).toLocaleString("en-US", {
      style: "currency",
      currency: "USD",
      minimumFractionDigits: n % 100 ? 2 : 0,
    });
  const colors = [
    "#087f76",
    "#5773d9",
    "#eda84a",
    "#9c73d3",
    "#3989ab",
    "#b55568",
  ];
  let claims,
    focus = null,
    mode = "Revenue",
    group = "payer",
    last,
    toast,
    installEvent;
  const titles = {
    Revenue: "Revenue overview",
    Finance: "Financial overview",
    Clinical: "Clinical overview",
    Quality: "Risk & quality",
    Operations: "Operations overview",
  };
  const labels = {
    Command:"Command center",
    RevenueOps:"Revenue operations",
    Lab:"Simulation Lab",
    Recover: "Recovery",
    Audit: "Payment audit",
    Prevent: "Prevention",
    IQ: "MedOps IQ",
    Fees: "Outcome fees",
  };
  const btn = (n, tab) =>
    '<button data-tab="' +
    n +
    '" ' +
    (tab === n ? 'aria-current="page" class="chosen"' : "") +
    ">" +
    icon(n) +
    (labels[n] || n) +
    "</button>";
  const active = (c) => c.status !== "Closed";
  const sum = (list, key) => list.reduce((v, r) => v + r[key], 0);
  function groupsOf(rows, key, value) {
    const buckets = new Map();
    for (const c of rows)
      buckets.set(c[key], (buckets.get(c[key]) || 0) + (value ? c[value] : 1));
    return [...buckets].sort((a, b) => b[1] - a[1]);
  }
  function bars(rows, key, value) {
    const items = groupsOf(rows, key, value);
    return (
      items
        .map(
          ([name, n]) =>
            '<button class="barItem" data-field="' +
            key +
            '" data-value="' +
            esc(name) +
            '"><span>' +
            esc(name) +
            '</span><svg viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="8" rx="2" fill="#edf2f6"/><rect width="' +
            (100 * n) / (items[0][1] || 1) +
            '" height="8" rx="2" fill="#098478"/></svg><strong>' +
            (value ? money(n) : n) +
            "</strong></button>",
        )
        .join("") || "<p>No open balances</p>"
    );
  }
  function ring(rows, key) {
    const items = groupsOf(rows, key, "open"),
      total = sum(rows, "open");
    if (!total) return "<p>No outstanding balance</p>";
    let offset = 0;
    const arcs = items
      .map(([, n], i) => {
        const size = (n * 100) / total,
          gap = items.length > 1 ? Math.min(0.7, size / 8) : 0;
        const arc =
          '<circle cx="80" cy="80" r="67" pathLength="100" stroke="' +
          colors[i % colors.length] +
          '" stroke-dasharray="' +
          (size - gap) +
          ' 100" stroke-dashoffset="' +
          -offset +
          '"/>';
        offset += size;
        return arc;
      })
      .join("");
    return (
      '<div class="ring"><div><svg viewBox="0 0 160 160" aria-hidden="true">' +
      arcs +
      "</svg><span><strong>" +
      esc(money(total)) +
      "</strong>Open balance</span></div><div>" +
      items
        .map(
          ([name, n], i) =>
            '<button data-field="' +
            key +
            '" data-value="' +
            esc(name) +
            '"><svg viewBox="0 0 10 10" aria-hidden="true"><circle r="5" cx="5" cy="5" fill="' +
            colors[i % colors.length] +
            '"/></svg>' +
            esc(name) +
            "<strong>" +
            Math.round((n * 100) / total) +
            '%</strong><span class="sr">' +
            money(n) +
            "</span></button>",
        )
        .join("") +
      "</div></div>"
    );
  }
  function analytics() {
    const data = state.suite,
      rows = data.claims.filter(active),
      m = state.metrics;
    const cards = [
      ["Open claims", m[0][1], "Claims", "open"],
      ["Outstanding", m[1][1], "Fees", "open"],
      ["Due within 3 days", m[2][1], "clock", "urgent"],
      ["Recovered", m[3][1], "Recover", "Recover"],
    ];
    let field = group,
      opposite = "reason",
      links = [],
      heading = "Outstanding by",
      unit = "open";
    if (mode === "Finance") {
      cards.splice(
        2,
        2,
        ["Earned fees", money(sum(data.claims, "fee")), "Fees", "Fees"],
        ["Billed fees", money(sum(data.claims, "billed")), "Fees", "Fees"],
      );
      links = ["Fees", "Audit", "Benchmarks", "Practice"];
    }
    if (mode === "Clinical") {
      field = "specialty";
      unit = null;
      heading = "Open claims by";
      cards.splice(1, 1, [
        "Manual reviews",
        rows.filter((x) => x.manual_review).length,
        "Audit",
        "review",
      ]);
      if (data.intelligence)
        cards[3] = [
          "Charts",
          data.intelligence.charts.length,
          "Charts",
          "Charts",
        ];
      links = ["Specialties", "Charts", "IQ", "Prevent"];
    }
    if (mode === "Quality") {
      const task = (area) =>
        data.pathways.filter((d) => d.product === area).flatMap((d) => d.tasks);
      const tasks = data.pathways.flatMap((d) => d.tasks);
      cards.splice(
        0,
        4,
        ...["Risk", "Quality"].map((k) => [
          k + " open",
          task(k).filter((t) => t.state !== "Reviewed").length,
          k,
          k,
        ]),
        ["Overdue", tasks.filter((t) => t.overdue).length, "clock", "overdue"],
        [
          "Reviewed",
          tasks.filter((t) => t.state === "Reviewed").length,
          "Audit",
          "reviewed",
        ],
      );
      links = ["Population", "Risk", "Quality", "IQ"];
    }
    if (mode === "Operations") {
      field = "owner";
      opposite = "status";
      unit = null;
      heading = "Open claims by";
      cards[3] = [
        "Follow-ups due",
        rows.filter((c) => c.alert).length,
        "clock",
        "follow",
      ];
      links = ["Reliability", "Connections", "Practice", "Outreach"];
    }
    $("title").textContent = titles[mode];
    $("stats").innerHTML = (window.layoutPrefs?.cards || [0, 1, 2, 3])
      .map((i) => cards[i])
      .map(
        ([name, n, i, target]) =>
          '<button data-scope="' +
          target +
          '"><span>' +
          icon(i) +
          "</span>" +
          esc(name) +
          "<strong>" +
          esc(n) +
          "</strong></button>",
      )
      .join("");
    const rail = links.length
      ? '<div class="shortcuts">' +
        links
          .filter((k) => dashboard.pages.includes(k))
          .map(
            (k) =>
              '<button data-page="' +
              k +
              '">' +
              icon(k) +
              (labels[k] || k) +
              icon("arrow") +
              "</button>",
          )
          .join("") +
        "</div>"
      : "";
    const opts = ["Revenue", "Finance"].includes(mode)
      ? '<select id="dimension" aria-label="Group balances by">' +
        ["payer", "owner", "specialty", "status"]
          .map(
            (k) =>
              "<option " +
              (field === k ? "selected" : "") +
              ' value="' +
              k +
              '">' +
              k[0].toUpperCase() +
              k.slice(1) +
              "</option>",
          )
          .join("") +
        "</select>"
      : "";
    const graph =
      mode === "Quality"
        ? ["Risk", "Quality"]
            .map(
              (k) =>
                '<section class="viz"><h2>' +
                k +
                " reviews</h2>" +
                progress(
                  data.pathways.filter((d) => d.product === k),
                  k,
                ) +
                "</section>",
            )
            .join("")
        : '<section class="viz"><div class="vizHead"><h2>' +
          heading +
          " " +
          field +
          "</h2>" +
          opts +
          '</div><div class="bars">' +
          bars(rows, field, unit) +
          '</div></section><section class="viz"><h2>Balance by ' +
          opposite +
          "</h2>" +
          ring(rows, opposite) +
          "</section>";
    $("insights").innerHTML = rail + '<div class="graphs">' + graph + "</div>";
  }
  function progress(plans, k) {
    return (
      plans
        .map((d) => {
          const n = d.tasks.length,
            done = d.tasks.filter((t) => t.state === "Reviewed").length;
          return (
            '<button class="measure" data-page="' +
            k +
            '">' +
            esc(d.name) +
            " · " +
            esc(d.period) +
            "<strong>" +
            done +
            " / " +
            n +
            '</strong><progress max="' +
            (n || 1) +
            '" value="' +
            done +
            '"></progress></button>'
          );
        })
        .join("") ||
      '<p>No approved cohorts yet.</p><button data-page="Population">Review inputs</button>'
    );
  }
  function reset() {
    focus = null;
    $("search").value = "";
    $("filter").selectedIndex = 0;
    $("order").selectedIndex = 0;
  }
  const dashboard = (window.dashboard = {
    pages: [],
    configure(pref) {
      if (pref.mode && (pref.mode !== "Quality" || state.suite.pathways))
        mode = pref.mode;
      if (pref.group) group = pref.group;
      $("perspective").value = mode;
      if ($("location").textContent === "Overview") analytics();
    },
    update() {
      document.body.classList.toggle("readonly", state.read_only);
      claims = new Map(state.suite.claims.map((c) => [c.id, c]));
      last = new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      });
      $("refresh").title = "Last updated " + last;
      $("perspective").innerHTML = Object.keys(titles)
        .filter((k) => k !== "Quality" || state.suite.pathways)
        .map((k) => "<option>" + k + "</option>")
        .join("");
      if (![...$("perspective").options].some((o) => o.value === mode))
        mode = "Revenue";
      $("perspective").value = mode;
    },
    layout(tab, names) {
      this.pages = ["Overview", ...names];
      $("products").innerHTML = Object.entries(groups)
        .map(
          ([title, items]) =>
            "<h3>" +
            title +
            "</h3>" +
            items
              .filter((n) => this.pages.includes(n))
              .map((n) => btn(n, tab))
              .join(""),
        )
        .join("");
      $("location").textContent = labels[tab] || tab;
      document.title = $("location").textContent + " · " + cfg.brand;
      const home = tab === "Overview";
      $("workspace").hidden = home || tab === "Claims";
      $("worklist").hidden = !$("workspace").hidden;
      $("insights").hidden =
        $("stats").hidden =
        $("perspective").hidden =
          !home;
      $("label").textContent = home
        ? (state.demo
            ? "Synthetic data"
            : state.read_only
              ? "Read only"
              : "Workspace") +
          "  /  Updated " +
          last
        : cfg.label;
      $("sub").hidden = home;
      $("title").textContent = cfg.title;
      $("strip").hidden = !home;
      if (home) analytics();
      document
        .querySelectorAll("footer button")
        .forEach((b) =>
          b.setAttribute(
            "aria-current",
            b.dataset.page === tab ? "page" : "false",
          ),
        );
    },
    measures(rows) {
      return (
        '<div class="measureGrid">' +
        rows
          .filter((q) => q.bps != null)
          .map(
            (q) =>
              '<div class="measure">' +
              esc(q.provider) +
              " · " +
              esc(q.measure) +
              "<strong>" +
              q.bps / 100 +
              '%</strong><progress max="10000" value="' +
              Number(q.bps) +
              '"></progress></div>',
          )
          .join("") +
        "</div>"
      );
    },
    refine(rows) {
      const index = $("order").selectedIndex;
      if (focus) rows = rows.filter((r) => focus.test(claims.get(r.id), r));
      $("clear").hidden =
        !focus && !$("search").value && !$("filter").selectedIndex;
      $("clear").textContent = (focus?.label || "Clear filters") + " ×";
      return index
        ? rows.sort((a, b) =>
            index === 1
              ? claims.get(a.id).due.localeCompare(claims.get(b.id).due)
              : claims.get(b.id).open - claims.get(a.id).open,
          )
        : rows;
    },
    open(id) {
      reset();
      selected = id;
      switchPage("Claims");
      $("panel").focus();
    },
    close() {
      document.body.classList.remove("expanded");
      $("menu").setAttribute("aria-expanded", "false");
      $("shade").hidden = true;
      $("rail").inert = matchMedia("(max-width: 960px)").matches;
    },
    notice(message) {
      clearTimeout(toast);
      $("notice").hidden = false;
      $("notice").textContent = message;
      toast = setTimeout(() => ($("notice").hidden = true), 5500);
    },
  });
  $("perspective").onchange = (e) => {
    mode = e.target.value;
    reset();
    analytics();
    render();
  };
  $("insights").onchange = (e) => {
    if (e.target.id === "dimension") {
      group = e.target.value;
      analytics();
      $("dimension").focus();
    }
  };
  $("clear").onclick = () => {
    reset();
    render();
    $("search").focus();
  };
  $("order").onchange = render;
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const { field, value, page, scope } = b.dataset;
    if (page) {
      reset();
      switchPage(page);
      return;
    }
    if (!field && !scope) return;
    if (dashboard.pages.includes(scope)) {
      switchPage(scope);
      return;
    }
    if (["overdue", "reviewed"].includes(scope)) {
      const label = scope === "overdue" ? "Overdue" : "Reviewed";
      const dest = state.suite.pathways.find((p) =>
        p.tasks.some((t) =>
          label === "Overdue" ? t.overdue : t.state === label,
        ),
      );
      if (!dest) return dashboard.notice("No matching reviews");
      switchPage(dest.product);
      $("rqFilter").value = label;
      $("rqFilter").dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    reset();
    const tests = {
      urgent: (c, r) => r.urgent,
      open: active,
      review: (c) => active(c) && c.manual_review,
      follow: (c) => c.alert,
    };
    focus = {
      label: value || b.textContent.replace(/[\d$,.]+$/, ""),
      test: field ? (c) => active(c) && c[field] === value : tests[scope],
    };
    render();
    $("clear").focus();
    $("clear").scrollIntoView({ block: "center" });
  });
  $("home").onclick = () => {
    reset();
    switchPage("Overview");
  };
  $("menu").onclick = $("more").onclick = () => {
    $("rail").inert = false;
    document.body.classList.add("expanded");
    $("shade").hidden = false;
    $("menu").setAttribute("aria-expanded", "true");
    $("products").querySelector("button")?.focus();
  };
  $("shade").onclick = () => {
    dashboard.close();
    $("menu").focus();
  };
  matchMedia("(max-width: 960px)").onchange = () => dashboard.close();
  dashboard.close();
  $("quick").innerHTML = icon("search") + "Quick search <kbd>Ctrl K</kbd>";
  $("menu").innerHTML = icon("more");
  document
    .querySelectorAll("footer button")
    .forEach((b, i) =>
      b.insertAdjacentHTML(
        "afterbegin",
        icon(["Overview", "Insights", "Alerts", "Claims", "search", "more"][i]),
      ),
    );
  function matches() {
    const q = $("query").value.trim().toLowerCase();
    $("matches").replaceChildren();
    const add = (title, text, fn) => {
      if (
        !text.toLowerCase().includes(q) ||
        $("matches").childElementCount >= 30
      )
        return;
      const b = document.createElement("button");
      b.textContent = title;
      b.onclick = () => {
        $("palette").close();
        fn();
      };
      $("matches").append(b);
    };
    for (const k of dashboard.pages)
      add(labels[k] || k, k + " " + (labels[k] || ""), () => {
        reset();
        switchPage(k);
      });
    for (const r of state.rows)
      add(
        r.title + " · " + r.subtitle,
        r.title + " " + r.subtitle + " " + r.meta,
        () => dashboard.open(r.id),
      );
    if (!$("matches").childElementCount)
      $("matches").textContent = "No matches";
  }
  $("query").oninput = matches;
  $("query").onkeydown = (e) => {
    if (e.key === "Enter") $("matches").firstElementChild?.click();
  };
  $("quick").onclick = $("find").onclick = () => {
    if (!state) return;
    dashboard.close();
    $("query").value = "";
    matches();
    $("palette").showModal();
    $("query").focus();
  };
  $("dismiss").onclick = () => $("palette").close();
  document.addEventListener("keydown", (e) => {
    if (e.key === "Tab" && document.body.classList.contains("expanded")) {
      const buttons = [...$("rail").querySelectorAll("button:not([hidden])")];
      if (e.shiftKey && document.activeElement === buttons[0]) {
        e.preventDefault();
        buttons.at(-1)?.focus();
      } else if (!e.shiftKey && document.activeElement === buttons.at(-1)) {
        e.preventDefault();
        buttons[0]?.focus();
      }
    }
    if (e.key === "Escape" && document.body.classList.contains("expanded"))
      $("shade").click();
    if (
      (e.ctrlKey || e.metaKey) &&
      e.key.toLowerCase() === "k" &&
      !document.querySelector("dialog[open]")
    ) {
      e.preventDefault();
      $("quick").click();
    }
  });
  $("refresh").onclick = async () => {
    if (busy) return;
    busy = true;
    try {
      await sync();
      dashboard.notice("Workspace refreshed");
    } catch (e) {
      dashboard.notice(e.message);
    } finally {
      busy = false;
    }
  };
  if ("serviceWorker" in navigator)
    navigator.serviceWorker
      .register("/sw.js")
      .catch(() => dashboard.notice("App installation unavailable"));
  addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    installEvent = e;
    $("install").hidden = false;
  });
  $("install").onclick = async () => {
    if (installEvent) {
      await installEvent.prompt();
      installEvent = null;
      $("install").hidden = true;
    }
  };
  addEventListener("offline", () => {
    dashboard.notice("Offline. Changes cannot be saved.");
    $("mode").textContent = "Offline";
  });
  addEventListener("online", () => {
    $("mode").textContent = state?.demo ? "Sandbox" : "Workspace";
    dashboard.notice("Back online. Refresh to see current data.");
  });
})();
