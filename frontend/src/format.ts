// Small display helpers (dates, labels). No calculation happens here.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-05-10" -> "10 May 2026". Done by hand, without Date, so time zones can never shift a day. */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

export function fyLabel(startYear: number): string {
  return `${startYear}-${String(startYear + 1).slice(2)}`;
}

export const CATEGORY_LABEL: Record<string, string> = { ppe: "PPE", intangible: "Intangible", rou: "ROU" };

export const COMPONENT_LABEL: Record<string, string> = {
  not_assessed: "Not assessed",
  componentised: "Componentised",
  assessed_not_significant: "Assessed: not significant",
};

export const LEDGER_ROLE_LABEL: Record<string, string> = {
  gross_block: "Gross block",
  accumulated_depreciation: "Accumulated depreciation",
  depreciation_expense: "Depreciation expense",
  disposal_proceeds: "Disposal proceeds",
  cwip: "CWIP",
};

export const LINE_ITEM_LABEL: Record<string, string> = {
  gross_block: "Gross block",
  accumulated_depreciation: "Accumulated depreciation",
  net_block: "Net block",
  additions: "Additions",
  disposal_cost: "Disposals (at cost)",
  disposal_proceeds: "Disposal proceeds",
  depreciation_charge: "Depreciation charge",
  cwip_balance: "Capital work in progress",
};

export const CHECK_LABEL: Record<string, string> = {
  REGISTER_VS_LEDGER: "Register vs ledger",
  DEPRECIATION_RECOMPUTATION: "Depreciation recomputation",
  ADDITIONS: "Additions",
  CAPITALISATION_THRESHOLD: "Capitalisation threshold",
  DISPOSALS: "Disposals",
  CWIP_PUT_TO_USE: "CWIP put to use",
  CWIP_BALANCE: "CWIP register vs ledger",
  FULLY_DEPRECIATED_IN_USE: "Fully depreciated, in use",
};

/** Finding types that come from reconciliation (these can be explained in writing). */
export const RECON_FINDING_TYPES = new Set([
  "LEDGER_NOT_MAPPED", "REGISTER_LEDGER_DIFFERENCE", "DEPRECIATION_DIFFERENCE", "ADDITIONS_DIFFERENCE",
  "ADDITION_BELOW_CAPITALISATION_THRESHOLD", "DISPOSAL_ZERO_CONSIDERATION", "DISPOSAL_PROCEEDS_DIFFERENCE",
  "DISPOSAL_COST_DIFFERENCE", "LEDGER_DISPOSAL_WITHOUT_REGISTER", "CWIP_NOT_TRANSFERRED", "FULLY_DEPRECIATED_IN_USE",
  "CWIP_LEDGER_DIFFERENCE", "ASSET_NOT_COMPUTABLE", "MAPPED_ACCOUNT_MISSING_FROM_TB", "TB_ACCOUNT_NOT_MAPPED",
]);

export function humanise(code: string): string {
  const text = code.replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}
