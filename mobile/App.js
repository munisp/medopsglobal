import React, { useEffect, useRef, useState } from "react";
import {
  AppState,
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
import * as Browser from "expo-web-browser";

Browser.maybeCompleteAuthSession();
const origin = process.env.EXPO_PUBLIC_MEDOPS_ORIGIN;
const issuer = process.env.EXPO_PUBLIC_MEDOPS_ISSUER;
const clientId = process.env.EXPO_PUBLIC_MEDOPS_CLIENT_ID;
const configured =
  /^https:\/\/[\w.-]+(:\d+)?$/.test(origin) &&
  /^https:\/\/[\w.-]+(:\d+)?(\/[\w.-]+)*$/.test(issuer) &&
  !!clientId;
const redirectUri = Auth.makeRedirectUri({
  scheme: "medopsglobal",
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
function Summary({ data, reload, busy, quit, stamp }) {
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
        {reviews
          ? "Risk & quality"
          : counts
            ? "Open queues"
            : "Revenue overview"}
      </Text>
      <View style={s.line}>
        {["Revenue", "Queues", ...(data.reviews ? ["Reviews"] : [])].map(
          (k) => (
            <Button
              key={k}
              title={k}
              selected={tab === k}
              onPress={() => setTab(k)}
            />
          ),
        )}
      </View>
      {reviews ? (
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
      if (v !== "active" && session.current) lock();
    });
    return () => listener.remove();
  }, []);
  async function load() {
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
        const response = await fetch(origin + "/mobile/overview", {
          headers: { Authorization: "Bearer " + session.current },
          credentials: "omit",
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) throw Error();
        const report = await response.json();
        if (report.demo !== false || !Array.isArray(report.metrics))
          throw Error();
        if (generation.current === id) {
          setData(report);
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
        <Summary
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
          <Text style={s.meta}>MEDOPS GLOBAL</Text>
          <Text style={s.title}>Your practice at a glance</Text>
          <Text style={s.body}>
            Review balances, open queues and quality work. Use the full
            workspace for individual records and approvals.
          </Text>
          {configured ? (
            <Button
              title={busy ? "Connecting…" : "Sign in with your organization"}
              disabled={busy}
              selected
              onPress={load}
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
                setData(sample);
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
