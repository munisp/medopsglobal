(() => {
  const $ = (k) => document.getElementById(k);
  const role = new URLSearchParams(location.search).get("role");
  const labels = {
    patient:
      "Check the progress of a claim and ask the practice to call you. Claim status does not establish what you owe.",
    provider:
      "Review filing deadlines and ask the team to check documentation.",
    payer:
      "Review the disputed amount and request clarification from the practice.",
  };
  if (!Object.hasOwn(labels, role)) {
    $("msg").textContent = "Use the portal link supplied by your organization.";
    return;
  }
  $("role").textContent = role + " portal";
  $("help").textContent = labels[role];
  const append = (parent, tag, value) => {
    const n = document.createElement(tag);
    n.textContent = value;
    parent.append(n);
    return n;
  };
  let generation = 0;
  async function load(share) {
    const id = ++generation;
    $("cards").replaceChildren();
    try {
      const res = await fetch("/portal-data/" + role, {
        method: share ? "POST" : "GET",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": crypto.randomUUID(),
        },
        cache: "no-store",
        body: share ? JSON.stringify({ share }) : undefined,
      });
      if (id !== generation) return;
      if (res.status === 401) {
        $("msg").textContent = "Sign in with your portal account. ";
        append($("msg"), "a", "Sign in").href = "/login?portal=" + role;
        return;
      }
      if (!res.ok) throw Error();
      const data = await res.json();
      if (id !== generation || document.hidden) return;
      $("msg").textContent = data.records.length
        ? share
          ? "Request recorded."
          : "Only records explicitly shared with this account appear here."
        : "No active grants. Contact the practice if you need access.";
      for (const r of data.records) {
        const box = append($("cards"), "section", "");
        box.className = "viz";
        append(box, "h2", r.reference);
        append(box, "p", "Claim status · " + r.status);
        if (r.reason)
          append(box, "p", r.reason + " · Filing deadline " + r.due);
        if (r.disputed != null)
          append(box, "p", "Disputed USD " + (r.disputed / 100).toFixed(2));
        const list = append(box, "ol", "");
        list.className = "journey";
        for (const step of r.journey) {
          append(list, "li", data.action + " · " + step.day);
          if (step.completed)
            append(list, "li", "Completed · " + step.completed);
        }
        if (!r.journey.length || r.journey.at(-1).completed) {
          const b = append(box, "button", data.action);
          b.className = "primary";
          b.onclick = () => {
            if (confirm("Record this request with the practice?"))
              load(r.share);
          };
        } else append(box, "p", "Your request is awaiting review.");
        append(box, "p", "Access expires " + r.expires);
      }
    } catch {
      $("msg").textContent =
        "Access unavailable. Refresh to verify the current status.";
    }
  }
  $("reload").onclick = () => load();
  $("exit").onclick = async () => {
    generation++;
    $("cards").replaceChildren();
    await fetch("/logout", { method: "POST" });
    location.replace("/login?portal=" + role);
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      generation++;
      $("cards").replaceChildren();
    } else load();
  });
  setInterval(() => {
    if (!document.hidden) load();
  }, 60000);
  load();
})();
