import React, { useEffect, useRef, useState } from "react";
import {
  AppState,
  Platform,
  Alert,
  TextInput,
  Linking,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import * as Auth from "expo-auth-session";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as Crypto from "expo-crypto";
import * as Browser from "expo-web-browser";

Browser.maybeCompleteAuthSession();
const iq = process.env.EXPO_PUBLIC_MEDOPS_PRODUCT === "iq";
const origin = process.env.EXPO_PUBLIC_MEDOPS_ORIGIN;
const issuer = process.env.EXPO_PUBLIC_MEDOPS_ISSUER;
const clientId = process.env.EXPO_PUBLIC_MEDOPS_CLIENT_ID;
const configured =
  /^https:\/\/[\w.-]+(:\d+)?$/.test(origin) &&
  /^https:\/\/[\w.-]+(:\d+)?(\/[\w.-]+)*$/.test(issuer) &&
  !!clientId;
const redirectUri = Auth.makeRedirectUri({
  scheme: iq ? "medopsiq" : "medopsglobal",
  path: "callback",
});
const usd = (n) =>
  (n / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });
const sample = {
  demo: true,
  metrics: [
    ["Open claims", 4],
    ["Outstanding", "$9,745.00"],
    ["Due ≤ 3 days", 1],
    ["Recovered", "$0.00"],
  ],
  reasons: [
    ["Authorization", 420000],
    ["Documentation", 310000],
    ["Underpayment", 165000],
    ["Eligibility", 79500],
  ],
  statuses: [["Investigate", 4]],
  reviews: {
    Risk: { reviewed: 15, total: 21, overdue: 1 },
    Quality: { reviewed: 47, total: 50, overdue: 0 },
  },
};
function Button({ title, onPress, selected = false, disabled = false }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        s.btn,
        selected && s.active,
        pressed && { opacity: 0.65 },
      ]}
    >
      <Text style={[s.link, selected && { color: "white" }]}>{title}</Text>
    </Pressable>
  );
}
function Bar({ label, value, part }) {
  return (
    <View accessible style={{ marginTop: 16 }}>
      <View style={s.line}>
        <Text style={s.body}>{label}</Text>
        <Text style={s.bold}>{value}</Text>
      </View>
      <View style={s.track}>
        <View
          style={{
            height: 10,
            borderRadius: 8,
            backgroundColor: "#087e76",
            width: Math.max(0, Math.min(100, part * 100)) + "%",
          }}
        />
      </View>
    </View>
  );
}
function Worklist({ session, demo }) {
  const [work, setWork] = useState(null),
    [msg, setMsg] = useState(""),
    [draft, setDraft] = useState(null),
    [busy, setBusy] = useState(false);
  const inflight = useRef(null);
  async function request(input) {
    if (inflight.current || !session.current) return;
    if (demo) {
      setWork({
        revision: 0,
        tasks: [
          {
            id: "synthetic",
            name: "PT-100",
            owner: "Ari",
            due: "2026-12-15",
            status: "Investigate",
          },
        ],
      });
      return;
    }
    const c = new AbortController();
    inflight.current = c;
    setBusy(true);
    const timer = setTimeout(() => c.abort(), 15000);
    try {
      const res = await fetch(origin + "/mobile/tasks", {
        method: input ? "POST" : "GET",
        cache: "no-store",
        credentials: "omit",
        headers: {
          Authorization: "Bearer " + session.current,
          "Content-Type": "application/json",
          "Idempotency-Key": Crypto.randomUUID(),
        },
        signal: c.signal,
        body: input ? JSON.stringify(input) : undefined,
      });
      if (!res.ok) {
        setMsg(
          res.status === 403
            ? "An active subscription and operator access are required."
            : "Refresh and verify the latest claim before retrying.",
        );
        setWork(null);
        return;
      }
      const next = await res.json();
      if (session.current) {
        setWork(next);
        setMsg(
          input ? "Change recorded. Refresh the overview for new totals." : "",
        );
        setDraft(null);
      }
    } catch {
      setWork(null);
      setMsg(
        "Connection interrupted. Refresh and check whether any change was recorded.",
      );
    } finally {
      clearTimeout(timer);
      inflight.current = null;
      setBusy(false);
    }
  }
  useEffect(() => {
    request();
    return () => inflight.current?.abort();
  }, []);
  function submit() {
    const { task, action, reason, owner, due } = draft;
    if (action !== "escalate" && !reason.trim()) {
      setMsg("Enter a reference or reason.");
      return;
    }
    const fields = {
      id: task.id,
      ...(action === "note"
        ? { note: reason, owner, due }
        : action === "prepare"
          ? { proof: reason }
          : { category: "Supervisor review" }),
    };
    Alert.alert(
      "Confirm " + task.name,
      action === "prepare"
        ? "Replace draft evidence and send for internal review?"
        : action === "note"
          ? "Update the assignment and deadline?"
          : "Escalate for supervisor review?",
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Confirm",
          onPress: () => request({ action, fields, rev: work.revision }),
        },
      ],
    );
  }
  return (
    <View style={{ gap: 12 }}>
      <Text style={s.body}>
        Open claims by deadline. Changes require confirmation.
      </Text>
      {msg !== "" && (
        <Text accessibilityRole="alert" style={s.body}>
          {msg}
        </Text>
      )}
      {!work && (
        <Button
          disabled={busy}
          title={busy ? "Loading…" : "Reload worklist"}
          onPress={() => request()}
        />
      )}
      {work?.tasks.length === 0 && <Text>No open tasks.</Text>}
      {work && draft ? (
        <View style={s.card}>
          <Text style={s.logo}>{draft.task.name}</Text>
          <Text style={s.body}>
            {draft.action === "note"
              ? "Reassign or update"
              : draft.action === "prepare"
                ? "Prepare internal appeal draft"
                : "Escalate for supervisor review"}
          </Text>
          {(draft.action === "note"
            ? ["owner", "due", "reason"]
            : draft.action === "prepare"
              ? ["reason"]
              : []
          ).map((k) => {
            const label =
              k === "due"
                ? "Deadline YYYY-MM-DD"
                : k === "owner"
                  ? "Owner"
                  : draft.action === "prepare"
                    ? "Evidence references"
                    : "Reason for update";
            return (
              <View key={k}>
                <Text style={s.bold}>{label}</Text>
                <TextInput
                  style={{
                    padding: 12,
                    color: "#102843",
                    borderColor: "#9bb3c5",
                    borderWidth: 1,
                    borderRadius: 8,
                    minHeight: 48,
                  }}
                  accessibilityLabel={label}
                  value={draft[k]}
                  maxLength={k === "due" ? 10 : 250}
                  onChangeText={(v) => setDraft({ ...draft, [k]: v })}
                />
              </View>
            );
          })}
          <Button
            title="Review change"
            selected
            disabled={busy}
            onPress={submit}
          />
          <Button
            title="Cancel"
            disabled={busy}
            onPress={() => setDraft(null)}
          />
        </View>
      ) : (
        work?.tasks.map((t) => (
          <View style={s.card} key={t.id}>
            <Text style={s.logo}>{t.name}</Text>
            <Text style={s.body}>
              {t.status} · {t.owner} · {t.due}
            </Text>
            {t.escalated && <Text style={s.bold}>Escalated</Text>}
            {!demo && (
              <View style={s.line}>
                {[
                  "note",
                  ...(["Investigate", "Review"].includes(t.status)
                    ? ["prepare"]
                    : []),
                  ...(t.escalated ? [] : ["escalate"]),
                ].map((k) => (
                  <Button
                    key={k}
                    title={
                      {
                        note: "Update",
                        prepare: "Prepare",
                        escalate: "Escalate",
                      }[k]
                    }
                    onPress={() => {
                      setMsg("");
                      setDraft({
                        task: t,
                        action: k,
                        owner: t.owner,
                        due: t.due,
                        reason: "",
                      });
                    }}
                  />
                ))}
              </View>
            )}
          </View>
        ))
      )}
    </View>
  );
}

async function requestPermission(session) {
  session.requestingPermission = true;
  try {
    return await Notifications.requestPermissionsAsync();
  } finally {
    session.requestingPermission = false;
  }
}

function Delivery({ session }) {
  const [message, setMessage] = useState(
    "Generic alerts only. Renew every seven days.",
  );
  const [saving, setSaving] = useState(false);
  async function enroll(enable) {
    if (saving) return;
    setSaving(true);
    try {
      if (!Device.isDevice) throw Error();
      if (Platform.OS === "android")
        await Notifications.setNotificationChannelAsync("operations", {
          name: "Operations",
          importance: Notifications.AndroidImportance.DEFAULT,
        });
      if (enable && !(await requestPermission(session)).granted) throw Error();
      if (!session.current) throw Error();
      const device = await Notifications.getDevicePushTokenAsync();
      if (!session.current) throw Error();
      const response = await fetch(origin + "/mobile/device", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + session.current,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          enable,
          subscription: {
            provider: Platform.OS === "ios" ? "apns" : "fcm",
            token: device.data,
          },
        }),
      });
      if (!response.ok) throw Error();
      setMessage(
        enable ? "Device enrolled for seven days." : "Device removed.",
      );
    } catch {
      setMessage("Check device permissions, sign-in and push configuration.");
    } finally {
      setSaving(false);
    }
  }
  return (
    <View style={s.card}>
      <Text style={s.logo}>Device alerts</Text>
      <Text style={s.body} accessibilityLiveRegion="polite">
        {message}
      </Text>
      <View style={s.line}>
        <Button
          title="Enable or renew"
          onPress={() => enroll(true)}
          disabled={saving}
        />
        <Button
          title="Disable"
          onPress={() => enroll(false)}
          disabled={saving}
        />
      </View>
    </View>
  );
}
function Summary({ session, data, reload, busy, quit, stamp }) {
  const [tab, setTab] = useState("Revenue");
  const reviews = tab === "Reviews" && data.reviews;
  const counts = tab === "Queues";
  const rows = counts ? data.statuses : data.reasons;
  const total = rows.reduce((n, [, v]) => n + v, 0);
  return (
    <ScrollView
      contentContainerStyle={s.wrap}
      refreshControl={<RefreshControl refreshing={busy} onRefresh={reload} />}
    >
      <View style={s.line}>
        <Text style={s.logo}>MedOps Global</Text>
        <Button title={data.demo ? "Exit demo" : "Lock"} onPress={quit} />
      </View>
      <Text style={s.meta}>
        {data.demo ? "SYNTHETIC PREVIEW" : "UPDATED " + stamp}
      </Text>
      <Text accessibilityRole="header" style={s.title}>
        {tab === "Work"
          ? "My worklist"
          : reviews
            ? "Risk & quality"
            : counts
              ? "Open queues"
              : "Revenue overview"}
      </Text>
      <View style={s.line}>
        {[
          "Revenue",
          "Queues",
          "Work",
          ...(data.reviews ? ["Reviews"] : []),
        ].map((k) => (
          <Button
            key={k}
            title={k}
            selected={tab === k}
            onPress={() => setTab(k)}
          />
        ))}
      </View>
      {tab === "Work" ? (
        <Worklist session={session} demo={data.demo} />
      ) : reviews ? (
        Object.entries(reviews).map(([k, v]) => (
          <View key={k} style={s.card}>
            <Text style={s.logo}>{k}</Text>
            <Bar
              label="Reviewed"
              value={v.reviewed + " of " + v.total}
              part={v.reviewed / (v.total || 1)}
            />
            <Text style={s.body}>
              {v.total - v.reviewed} remaining · {v.overdue} overdue
            </Text>
          </View>
        ))
      ) : (
        <>
          <View style={s.grid}>
            {data.metrics.map(([key, v]) => (
              <View key={key} style={[s.card, { width: "48%" }]}>
                <Text style={s.body}>{key}</Text>
                <Text style={s.num} adjustsFontSizeToFit numberOfLines={1}>
                  {v}
                </Text>
              </View>
            ))}
          </View>
          <View style={s.card}>
            <Text style={s.logo}>
              {counts ? "Claims by status" : "Balance by reason"}
            </Text>
            {rows.map(([key, n]) => (
              <Bar
                key={key}
                label={key}
                value={counts ? n : usd(n)}
                part={n / (total || 1)}
              />
            ))}
            {!rows.length && <Text style={s.body}>No open claims</Text>}
          </View>
        </>
      )}
      {!data.demo && (
        <>
          {data.native_push && <Delivery session={session} />}
          <Button title="Refresh" onPress={reload} disabled={busy} />
          <Button
            title="Open full workspace in browser"
            onPress={() => Linking.openURL(origin)}
          />
        </>
      )}
    </ScrollView>
  );
}
function PlanSummary({ data, busy, reload, quit, stamp }) {
  const page = data.page || 0;
  return (
    <ScrollView
      contentContainerStyle={s.wrap}
      refreshControl={
        <RefreshControl refreshing={busy} onRefresh={() => reload(page)} />
      }
    >
      <View style={s.line}>
        <Text style={s.logo}>MedOps IQ</Text>
        <Button title="Lock" onPress={quit} />
      </View>
      <Text style={s.meta}>
        {data.demo ? "SYNTHETIC PREVIEW" : "UPDATED " + stamp}
      </Text>
      <Text accessibilityRole="header" style={s.title}>
        Clinical review
      </Text>
      <Text style={s.body}>
        Assigned studies · {data.role} · Page {page + 1}
      </Text>
      {!data.studies.length && <Text style={s.body}>No assigned studies.</Text>}
      {data.studies.map((v, i) => (
        <View key={i} style={s.card}>
          <Text accessibilityRole="header" style={s.logo}>
            {[v.product, v.target, v.year].filter(Boolean).join(" · ")}
          </Text>
          <Text style={s.bold}>{v.phase}</Text>
          {v.reads != null && (
            <Bar
              label="Chart reads"
              value={v.reads + " of " + 2 * v.cases}
              part={v.reads / (2 * v.cases)}
            />
          )}
          {v.remaining != null && (
            <Text style={s.body}>{v.remaining} assigned readings left</Text>
          )}
        </View>
      ))}
      <View style={s.line}>
        {page > 0 && (
          <Button
            disabled={busy}
            title="Previous"
            onPress={() => reload(page - 1)}
          />
        )}
        {data.more && (
          <Button
            disabled={busy}
            title="Next"
            onPress={() => reload(page + 1)}
          />
        )}
      </View>
      <Text style={s.body}>
        Use the approved workspace for clinical decisions and evidence
        downloads.
      </Text>
    </ScrollView>
  );
}
const Dashboard = iq ? PlanSummary : Summary;
function Session() {
  const [data, setData] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [stamp, setStamp] = useState("");
  const session = useRef(null),
    generation = useRef(0),
    inflight = useRef(null);
  function lock() {
    generation.current++;
    session.current = null;
    inflight.current?.abort();
    setData(null);
    setBusy(false);
    setError("");
  }
  useEffect(() => {
    const listener = AppState.addEventListener("change", (v) => {
      if (v === "inactive" && session.requestingPermission) return;
      if (v !== "active" && session.current) lock();
    });
    return () => listener.remove();
  }, []);
  async function load(page = 0) {
    if (busy || !configured) return;
    const id = ++generation.current;
    setBusy(true);
    setError("");
    try {
      if (!session.current) {
        const discovery = await Auth.fetchDiscoveryAsync(issuer);
        if (
          !discovery.authorizationEndpoint?.startsWith("https://") ||
          !discovery.tokenEndpoint?.startsWith("https://")
        )
          throw Error();
        const request = new Auth.AuthRequest({
          clientId,
          redirectUri,
          responseType: Auth.ResponseType.Code,
          scopes: ["openid", "profile"],
          usePKCE: true,
        });
        const result = await request.promptAsync(discovery);
        if (result.type === "cancel" || result.type === "dismiss") return;
        if (
          result.type !== "success" ||
          !result.params.code ||
          !request.codeVerifier
        )
          throw Error();
        const response = await Auth.exchangeCodeAsync(
          {
            code: result.params.code,
            clientId,
            redirectUri,
            extraParams: { code_verifier: request.codeVerifier },
          },
          discovery,
        );
        if (generation.current !== id || AppState.currentState !== "active")
          return;
        session.current = response.accessToken;
      }
      const controller = new AbortController();
      inflight.current = controller;
      const timer = setTimeout(() => controller.abort(), 15000);
      try {
        const response = await fetch(
          origin + (iq ? "/mobile/iq?page=" + page : "/mobile/overview"),
          {
            headers: { Authorization: "Bearer " + session.current },
            credentials: "omit",
            cache: "no-store",
            signal: controller.signal,
          },
        );
        if (!response.ok) throw Error();
        const report = await response.json();
        if (
          report.demo !== false ||
          (iq
            ? report.product !== "iq" || !Array.isArray(report.studies)
            : !Array.isArray(report.metrics))
        )
          throw Error();
        if (generation.current === id) {
          setData({ ...report, page });
          setStamp(new Date().toLocaleTimeString());
        }
      } finally {
        clearTimeout(timer);
      }
    } catch {
      if (generation.current === id) {
        lock();
        setError(
          "Unable to load your workspace. Check connectivity and sign in again.",
        );
      }
    } finally {
      if (generation.current === id) setBusy(false);
    }
  }
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: "#f4f7fb" }}>
      {data ? (
        <Dashboard
          session={session}
          data={data}
          busy={busy}
          reload={data.demo ? () => {} : load}
          quit={lock}
          stamp={stamp}
        />
      ) : (
        <ScrollView
          contentContainerStyle={[
            s.wrap,
            { flexGrow: 1, justifyContent: "center" },
          ]}
        >
          <Text style={s.meta}>{iq ? "MEDOPS IQ" : "MEDOPS GLOBAL"}</Text>
          <Text style={s.title}>
            {iq ? "Payer review overview" : "Your practice at a glance"}
          </Text>
          <Text style={s.body}>
            {iq
              ? "Monitor assigned studies without downloading member records."
              : "Review balances, open queues and quality work. Operators can update claims and escalate reviews. Use the full workspace for approvals."}
          </Text>
          {configured ? (
            <Button
              title={busy ? "Connecting…" : "Sign in with your organization"}
              disabled={busy}
              selected
              onPress={() => load()}
            />
          ) : (
            <Text style={s.body}>Organization sign-in is not configured.</Text>
          )}
          {!configured && (
            <Button
              title="Explore synthetic demo"
              selected
              onPress={() => {
                session.current = "demo";
                setData(
                  iq
                    ? {
                        demo: true,
                        role: "director",
                        studies: [
                          {
                            product: "Quality",
                            year: "2025",
                            target: "DEMO-Q",
                            phase: "Reading",
                            reads: 15,
                            cases: 12,
                          },
                        ],
                      }
                    : sample,
                );
              }}
            />
          )}
          {error !== "" && (
            <Text accessibilityRole="alert" style={s.body}>
              {error}
            </Text>
          )}
        </ScrollView>
      )}
    </SafeAreaView>
  );
}
export default function App() {
  return (
    <SafeAreaProvider>
      <Session />
    </SafeAreaProvider>
  );
}
const s = StyleSheet.create({
  wrap: {
    padding: 20,
    gap: 16,
    width: "100%",
    maxWidth: 760,
    alignSelf: "center",
  },
  line: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 6,
  },
  grid: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    rowGap: 12,
  },
  card: {
    backgroundColor: "white",
    padding: 16,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: "#dce5ee",
    gap: 8,
  },
  title: {
    fontWeight: "700",
    fontSize: 30,
    color: "#102843",
    letterSpacing: -0.9,
  },
  logo: { fontSize: 20, fontWeight: "700", color: "#102843" },
  num: { fontSize: 24, fontWeight: "700", color: "#102843" },
  body: { color: "#485f77", fontSize: 15, lineHeight: 23 },
  bold: { fontWeight: "600", color: "#102843", fontSize: 16 },
  btn: {
    minHeight: 48,
    borderRadius: 12,
    backgroundColor: "#e0efef",
    paddingHorizontal: 14,
    paddingVertical: 12,
    justifyContent: "center",
    alignItems: "center",
  },
  active: { backgroundColor: "#006961" },
  link: { fontWeight: "600", color: "#00564f", fontSize: 15 },
  meta: { fontWeight: "700", color: "#006961", letterSpacing: 1, fontSize: 12 },
  track: { marginTop: 6, backgroundColor: "#ebf1f7", borderRadius: 8 },
});
