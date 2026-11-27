// Reads scanned verification results from CSV text. The first line names the columns. Pure: no screen, no network.
import type { ScanRow } from "../types";

export const REQUIRED_COLUMNS = ["asset_code", "verified_by", "verified_on", "found", "scan_reference"] as const;
export const OPTIONAL_COLUMNS = ["observed_location", "observed_quantity", "discrepancy_type", "discrepancy_note"] as const;
const KNOWN: string[] = [...REQUIRED_COLUMNS, ...OPTIONAL_COLUMNS];

/** Split CSV text into rows of fields. Handles quoted fields, doubled quotes and line breaks inside quotes. */
export function splitCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  const body = text.replace(/^﻿/, "");
  for (let i = 0; i < body.length; i++) {
    const c = body[i];
    if (quoted) {
      if (c === '"' && body[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"' && field === "") quoted = true;
    else if (c === ",") { row.push(field); field = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && body[i + 1] === "\n") i++;
      row.push(field); rows.push(row); row = []; field = "";
    } else field += c;
  }
  row.push(field);
  rows.push(row);
  return rows.filter((r) => r.some((f) => f.trim() !== ""));
}

export function parseScanCsv(text: string): { rows: ScanRow[]; problems: string[] } {
  const [header, ...lines] = splitCsv(text);
  if (!header) return { rows: [], problems: [] };
  const names = header.map((h) => h.trim().toLowerCase());
  const problems: string[] = [];
  const missing = REQUIRED_COLUMNS.filter((c) => !names.includes(c));
  if (missing.length) problems.push(`The first line must name these columns: ${missing.join(", ")}`);
  const unknown = names.filter((n) => !KNOWN.includes(n));
  if (unknown.length) problems.push(`Unknown column(s): ${unknown.join(", ")}`);
  if (new Set(names).size !== names.length) problems.push("A column is named twice");
  if (problems.length) return { rows: [], problems };

  const rows: ScanRow[] = [];
  lines.forEach((line, index) => {
    const at = `Row ${index + 1}`;
    if (line.length !== names.length) { problems.push(`${at}: it has ${line.length} values, the first line names ${names.length}`); return; }
    const value = (name: string) => (names.includes(name) ? line[names.indexOf(name)].trim() : "");
    const found = value("found").toLowerCase();
    if (!["yes", "no"].includes(found)) problems.push(`${at}: "found" must be yes or no`);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value("verified_on"))) problems.push(`${at}: write the date as YYYY-MM-DD`);
    for (const name of REQUIRED_COLUMNS) if (!value(name)) problems.push(`${at}: ${name} is empty`);
    rows.push({
      asset_code: value("asset_code"), verified_by: value("verified_by"), verified_on: value("verified_on"), found: found === "yes",
      scan_reference: value("scan_reference"), observed_location: value("observed_location") || null,
      observed_quantity: value("observed_quantity") || null, discrepancy_type: value("discrepancy_type") || null,
      discrepancy_note: value("discrepancy_note") || null,
    });
  });
  if (!rows.length && !problems.length) problems.push("There is no row under the column names");
  return { rows: problems.length ? [] : rows, problems };
}
