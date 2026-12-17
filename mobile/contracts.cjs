"use strict";

function configurationValid(origin, issuer, clientId) {
  return (
    typeof origin === "string" &&
    /^https:\/\/[\w.-]+(:\d+)?$/.test(origin) &&
    typeof issuer === "string" &&
    /^https:\/\/[\w.-]+(:\d+)?(\/[\w.-]+)*$/.test(issuer) &&
    typeof clientId === "string" &&
    clientId.length > 0
  );
}

function overviewValid(report) {
  return Boolean(
    report &&
      report.demo === false &&
      Array.isArray(report.metrics) &&
      Array.isArray(report.reasons) &&
      Array.isArray(report.statuses) &&
      report.metrics.every((row) => Array.isArray(row) && row.length === 2),
  );
}

function iqValid(report) {
  return Boolean(
    report &&
      report.demo === false &&
      report.product === "iq" &&
      typeof report.role === "string" &&
      Array.isArray(report.studies),
  );
}

module.exports = { configurationValid, overviewValid, iqValid };
