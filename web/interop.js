(() => {
  window.showInterop = async (page = 0) => {
    const host = $("interop");
    if (!host) return;
    const request = async (payload) => {
      const msg = $("interopStatus");
      try {
        await call("/interoperability", payload);
        if (host === $("interop")) await window.showInterop(page);
      } catch {
        msg.textContent =
          "Request unavailable. Check the current revision, approved route, consent, dates and reviewer.";
      }
    };
    let data;
    try {
      data = await call("/interoperability?page=" + page);
    } catch {
      host.textContent = "Check integration roles and route configuration.";
      return;
    }
    if (host !== $("interop")) return;
    if (!data.enabled) {
      host.innerHTML =
        "<h2>Medplum exchange</h2><p>No approved Medplum route for this workspace. Connect a dedicated project to enable reviewed imports and task write-back.</p>";
      return;
    }
    const options = (items) =>
      items.map((x) => "<option>" + esc(x) + "</option>").join("");
    const purposes = data.writeback
      ? ["read", "documentation", "authorization", "reconcile"]
      : ["read"];
    const extras = data.types.filter(
      (t) => !["Patient", "ExplanationOfBenefit", "Task"].includes(t),
    );
    const jobs = data.jobs;
    host.innerHTML =
      "<h2>Medplum exchange</h2><p>" +
      esc(data.route) +
      " · FHIR R4 · Page " +
      (page + 1) +
      " · " +
      (data.writeback ? "Reviewed task write-back" : "Read only") +
      '</p><dl class="lab-stats">' +
      [
        ["For approval", ["Review"]],
        ["Imported", ["Imported"]],
        ["EHR pending", ["Waiting"]],
        ["Needs attention", ["Exception", "Held"]],
        ["Task complete", ["Completed"]],
      ]
        .map(
          ([name, states]) =>
            "<div><dt>" +
            name +
            "</dt><dd>" +
            jobs.filter((j) => states.includes(j.phase)).length +
            "</dd></div>",
        )
        .join("") +
      '</dl><p id="interopStatus" role="status"></p><button id="interopRefresh">Refresh transfers</button>' +
      (data.operator
        ? '<details><summary>Request an EOB import</summary><form id="interopForm"><p>Enter source IDs and the analyst-reviewed dispute. A second person must approve the transfer. Use references only.</p><div class="cm-fields">' +
          [
            ["patient", "Patient ID"],
            ["eob", "EOB ID"],
            ["consent", "Authorization reference"],
            ["expires", "Permission expires", "date"],
            ["owner", "Case owner"],
            ["amount", "Disputed amount (USD)", "number"],
            ["due", "Filing deadline", "date"],
          ]
            .map(
              ([id, name, type]) =>
                "<label>" +
                name +
                '<input required type="' +
                (type || "text") +
                '" name="' +
                id +
                '" ' +
                (type === "number" ? 'min="0.01" step="0.01"' : "") +
                "></label>",
            )
            .join("") +
          '<label>Reason<select name="reason">' +
          options([
            "Documentation",
            "Authorization",
            "Underpayment",
            "Eligibility",
          ]) +
          '</select></label><label>Outbound purpose<select name="purpose">' +
          options(purposes) +
          '</select></label></div><label>Optional linked records, one Type/id per line<textarea rows="3" name="additional" placeholder="Coverage/identifier"></textarea></label><p>' +
          esc(extras.join(" · ")) +
          '</p><button class="primary">Request approval</button></form></details>'
        : "") +
      '<div id="interopJobs"></div>';
    $("interopRefresh").onclick = () => window.showInterop(page);
    for (const [label, n] of [
      ["Previous page", page - 1],
      ["Next page", page + 1],
    ]) {
      if (n < 0 || (n > page && !data.more)) continue;
      const button = document.createElement("button");
      button.textContent = label;
      button.onclick = () => window.showInterop(n);
      $("interopRefresh").after(button);
    }
    if (data.operator)
      $("interopForm").onsubmit = (ev) => {
        ev.preventDefault();
        const p = Object.fromEntries(new FormData(ev.target));
        p.additional = p.additional
          .split(/\r?\n/)
          .map((x) => x.trim())
          .filter(Boolean)
          .map((line) => {
            const [type, ...rest] = line.split("/");
            return { type, id: rest.join("/") };
          });
        request({ ...p, action: "request" });
      };
    $("interopJobs").innerHTML =
      jobs
        .map((j, i) => {
          const actions = [];
          if (
            data.reviewer &&
            j.phase === "Review" &&
            j.requester !== data.actor
          )
            actions.push(["approve", "Approve import"]);
          if (
            j.phase === "Imported" &&
            j.purpose !== "read" &&
            data.reviewer &&
            j.reviewer === data.actor
          )
            actions.push(["send", "Authorize EHR task"]);
          if (["Imported", "Waiting", "Completed"].includes(j.phase))
            actions.push(["refresh", "Sync now"]);
          if (j.phase === "Held" && j.reviewer === data.actor && data.reviewer)
            actions.push(["retry", "Retry after review"]);
          if (j.phase !== "Revoked")
            actions.push(["revoke", "Stop future sync"]);
          return (
            '<details class="viz"><summary>' +
            esc(j.eob + " · " + j.phase + (j.status ? " · " + j.status : "")) +
            "</summary><p>" +
            esc(j.issue || "") +
            "</p><pre>" +
            esc(
              JSON.stringify(
                {
                  patient: j.patient,
                  records: j.selection,
                  dispute: j.fields,
                  consent: j.consent,
                  expires: j.expires,
                  requester: j.requester,
                  purpose: j.purpose,
                  claim: j.claim,
                  task: j.task,
                  versions: j.versions,
                },
                null,
                2,
              ),
            ) +
            '</pre><div class="actions">' +
            actions
              .map(
                ([action, title]) =>
                  '<button data-exchange="' +
                  action +
                  '" data-index="' +
                  i +
                  '">' +
                  title +
                  "</button>",
              )
              .join("") +
            "</div></details>"
          );
        })
        .join("") || "<p>No transfers requested yet.</p>";
    $("interopJobs").onclick = (ev) => {
      const b = ev.target.closest("[data-exchange]");
      if (!b) return;
      const j = jobs[b.dataset.index];
      if (
        b.dataset.exchange !== "refresh" &&
        !confirm(b.textContent + " for this transfer?")
      )
        return;
      request({ action: b.dataset.exchange, id: j.id, rev: j.rev });
    };
  };
})();
