"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Contracts = require("../contracts.cjs");

test("organization configuration requires exact HTTPS origins", () => {
  assert.equal(Contracts.configurationValid("https://medops.example", "https://id.example/realms/medops", "client"), true);
  assert.equal(Contracts.configurationValid("http://medops.example", "https://id.example/realm", "client"), false);
  assert.equal(Contracts.configurationValid("https://medops.example/path", "https://id.example/realm", "client"), false);
  assert.equal(Contracts.configurationValid("https://medops.example", "https://id.example/realm", ""), false);
  assert.equal(Contracts.configurationValid("https://user@medops.example", "https://id.example/realm", "client"), false);
});

test("overview rejects demo or malformed production payloads", () => {
  const valid = { demo: false, metrics: [["Open", 1]], reasons: [], statuses: [] };
  assert.equal(Contracts.overviewValid(valid), true);
  assert.equal(Contracts.overviewValid({ ...valid, demo: true }), false);
  assert.equal(Contracts.overviewValid({ ...valid, metrics: "invalid" }), false);
  assert.equal(Contracts.iqValid({ demo: false, product: "iq", role: "director", studies: [] }), true);
  assert.equal(Contracts.iqValid({ demo: false, product: "iq", studies: [] }), false);
});

test("access tokens remain memory-only and sessions clear on background lock", () => {
  const source = fs.readFileSync(path.join(__dirname, "..", "App.js"), "utf8");
  assert.match(source, /session\.current = response\.accessToken/);
  assert.match(source, /session\.current = null/);
  assert.match(source, /AppState\.addEventListener/);
  assert.doesNotMatch(source, /AsyncStorage|localStorage|SecureStore\.setItemAsync/);
});
