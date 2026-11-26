import type {
  Asset, AssetClass, AssetEvent, Basis, Block, BlockCompute, BookRow, Entity, Figures, Finding, ReconLine, ReconRun, RuleInfo, TrialBalance, YearLine,
} from "../types";

export const entity: Entity = {
  id: 1, code: "DEMO-FA", name: "Demo Manufacturing Pvt Ltd", framework: "ind_as", tax_regime: "normal", caro_status: "not_assessed",
  financial_year_start_month: 4, depreciation_convention: "exact_days", capitalisation_threshold: "10000.00", spine_ref: "DEMO-FA",
};

export const classPM: AssetClass = { id: 10, entity_id: 1, code: "PM", name: "Plant and machinery", asset_category: "ppe", schedule_ii_class_code: "PM_GENERAL", block_class_code: "PM_GENERAL", is_immovable: false, is_land: false };
export const classSW: AssetClass = { id: 11, entity_id: 1, code: "SW", name: "Software and licences", asset_category: "intangible", schedule_ii_class_code: null, block_class_code: "INTANGIBLES", is_immovable: false, is_land: false };

export const basis = (over: Partial<Basis> = {}): Basis => ({
  id: 100, asset_id: 1, basis: "schedule_ii", method: "straight_line", useful_life_years: "15.00", life_source: "schedule_ii_standard",
  life_justification: null, residual: "50000.00", residual_justification: null, start_on: null, version: 1, ...over,
});

export const asset = (over: Partial<Asset> = {}): Asset => ({
  id: 1, entity_id: 1, code: "PM-001", description: "CNC lathe", asset_class_id: 10, asset_category: "ppe", location: "Plant 1", quantity: "1.000",
  cost: "1000000.00", invoice_ref: null, acquired_on: "2026-04-20", available_for_use_on: "2026-05-10", put_to_use_on: "2026-05-10", disposed_on: null,
  shift_type: "single", is_additional_dep_eligible: false, schedule_ii_class_code: "PM_GENERAL", block_class_code: "PM_GENERAL", business_use_pct: "100.00",
  is_component: false, parent_asset_id: null, component_state: "not_assessed", component_basis: null, version: 3, bases: [basis(), basis({ id: 101, basis: "ind_as" })], open_findings: 0, ...over,
});

export const assets: Asset[] = [
  asset(),
  asset({ id: 2, code: "SW-001", description: "ERP licence", asset_class_id: 11, asset_category: "intangible", location: "Head office", cost: "300000.00", block_class_code: "INTANGIBLES",
    schedule_ii_class_code: null, component_state: "componentised", open_findings: 2, bases: [basis({ id: 102, asset_id: 2 })] }),
  asset({ id: 3, code: "PM-002", description: "Small pump", cost: "8000.00", location: null, put_to_use_on: "2026-06-05", bases: [basis({ id: 103, asset_id: 3 })] }),
];

export const yearLine = (over: Partial<YearLine> = {}): YearLine => ({
  fy_label: "2026-27", opening_wdv: "0.00", additions: "1000000.00", charge: "56566.21", disposals: "0.00", consideration: null, book_gain_loss: null,
  closing_wdv: "943433.79", closing_cost: "1000000.00", closing_accumulated: "56566.21", warnings: [], revaluation_change: "0.00", impairment: "0.00", ...over,
});

export const bookRows: BookRow[] = [
  { asset_id: 1, asset_code: "PM-001", basis: "schedule_ii", method: "straight_line", line: yearLine(), error: null },
  { asset_id: 1, asset_code: "PM-001", basis: "ind_as", method: "written_down", line: yearLine({ charge: "231205.94", closing_wdv: "768794.06" }), error: null },
  { asset_id: 2, asset_code: "SW-001", basis: "schedule_ii", method: "straight_line", line: yearLine({ charge: "75068.49", closing_wdv: "224931.51" }), error: null },
  { asset_id: 3, asset_code: "PM-002", basis: null, method: null, line: null, error: "Asset 'PM-002', basis schedule_ii: a useful life is required to compute depreciation" },
];

export const scheduleRules: RuleInfo[] = [
  { set_code: "schedule_ii", version_label: "Schedule II (amended 2014)", version_citation: "Companies Act", effective_from: "2014-04-01", effective_to: null, class_code: "PM_GENERAL",
    description: "Plant and machinery - general", rate_pct: null, life_years: "15.00", citation: "Schedule II", appendix_ref: "Part C, IV(i)(a)", verified: false },
  { set_code: "schedule_ii", version_label: "Schedule II (amended 2014)", version_citation: "Companies Act", effective_from: "2014-04-01", effective_to: null, class_code: "RESIDUAL_MAX",
    description: "Residual value limit", rate_pct: "5.0000", life_years: null, citation: "Schedule II", appendix_ref: "Part A, para 3(i)", verified: false },
];

export const blockRules = (label: string, from: string, to: string | null): RuleInfo[] => [
  { set_code: "it_block_rates", version_label: label, version_citation: label, effective_from: from, effective_to: to, class_code: "PM_GENERAL", description: "Plant and machinery - general",
    rate_pct: "15.0000", life_years: null, citation: label, appendix_ref: "Appendix I", verified: false },
  { set_code: "it_block_rates", version_label: label, version_citation: label, effective_from: from, effective_to: to, class_code: "FURNITURE", description: "Furniture and fittings",
    rate_pct: "10.0000", life_years: null, citation: label, appendix_ref: "Appendix I", verified: false },
];

export const provisionRules = (label: string, from: string, to: string | null): RuleInfo[] => [
  { set_code: "it_depreciation_provisions", version_label: label, version_citation: label, effective_from: from, effective_to: to, class_code: "BLOCK_WDV", description: null,
    rate_pct: null, life_years: null, citation: label, appendix_ref: null, verified: false },
];

export const block = (over: Partial<Block> = {}): Block => ({
  id: 5, entity_id: 1, block_class_code: "PM_GENERAL", tax_year_start: 2026, rate_pct: "15.0000", rule_version_id: 4, opening_wdv: "4000000.00", additions_full: "1000000.00",
  additions_half: "600000.00", deductions: "300000.00", additional_dep: "0.00", additional_dep_brought_forward: "0.00", additional_dep_deferred: "0.00",
  depreciation: "750000.00", normal_depreciation: "750000.00", closing_wdv: "4550000.00", version: 2, ...over,
});

export const figures: Figures = {
  rate_pct: "15.0000", opening_wdv: "4000000.00", additions_full: "1000000.00", additions_half: "600000.00", consideration_total: "300000.00", deductions: "300000.00",
  excess_consideration: "0.00", full_rate_pool: "4700000.00", half_rate_pool: "600000.00", normal_depreciation_full: "705000.00", normal_depreciation_half: "45000.00",
  normal_depreciation: "750000.00", additional_current: "0.00", additional_brought_forward: "0.00", additional_claimed: "0.00", additional_deferred: "0.00",
  depreciation: "750000.00", closing_wdv: "4550000.00",
};

export const drill = (over: Partial<BlockCompute> = {}): BlockCompute => ({
  block: block(), tax_year_label: "2026-27", opening_source: "entered", in_sync: true, figures,
  additions: [
    { asset_id: 1, asset_code: "MAY", kind: "acquire", cost: "1000000.00", acquired_on: "2026-04-20", put_to_use_on: "2026-05-10", days_in_use: 326, bucket: "full", additional_eligible: false, additional_current: "0.00", additional_deferred: "0.00" },
    { asset_id: 2, asset_code: "DEC", kind: "acquire", cost: "600000.00", acquired_on: "2026-04-25", put_to_use_on: "2026-12-10", days_in_use: 112, bucket: "half", additional_eligible: false, additional_current: "0.00", additional_deferred: "0.00" },
  ],
  deductions: [{ asset_id: 3, asset_code: "SOLD", occurred_on: "2026-08-15", consideration: "300000.00" }],
  not_yet_put_to_use: [], warnings: [],
  citations: { block_wdv: "Income-tax Act, 2025, s.33(1)-33(2)", half_rate_180_days: "Income-tax Act, 2025, s.33(4)", additional_depreciation: "Income-tax Act, 2025, s.33(8)-33(9)",
    capital_gain_block_ceases: "Income-tax Act, 2025, s.74", rate: "Income-tax Rules, 2026, Rule 25 and Appendix I", rate_edition: "Income-tax Rules, 2026", provisions_edition: "Income-tax Act, 2025" },
  ...over,
});

export const event = (over: Partial<AssetEvent> = {}): AssetEvent => ({
  id: 1, asset_id: 1, event_type: "acquire", basis: null, occurred_on: "2026-04-20", available_for_use_on: null, amount: "1000000.00", accumulated_depreciation: null,
  tax_adjustment: "0.00", tax_adjustment_reason: null, consideration: null, supersedes_event_id: null, correction_reason: null, created_by: 1, is_effective: true,
  superseded_by_event_id: null, is_registered_valuer: null, ...over,
});

export const finding = (over: Partial<Finding> = {}): Finding => ({
  id: 1, finding_type: "DEPRECIATION_DIFFERENCE", severity: "defect", status: "open", subject_table: "entity", subject_id: 1,
  message: "Entity - depreciation charge: Recomputed depreciation exceeds the ledger charge by ₹5,000.00", details: null, created_at: "2026-11-25T10:00:00Z",
  resolved_at: null, resolution_kind: null, resolution_note: null, ...over,
});

export const trialBalance: TrialBalance = {
  source: "fixture", snapshot_ref: "fixture:DEMO-FA:FY2026-27:signed-off", entity_ref: "DEMO-FA", period_start: "2026-04-01", period_end: "2027-03-31",
  locked_at: "2027-04-20T10:00:00+05:30", content_hash: "822d0ce84b0aaaaaaaaaaaaaaaaaaaaaa", is_balanced: true,
  lines: [
    { account_code: "1001", account_name: "Plant and Machinery - Cost", group_name: "PPE", closing_balance: "1598000.00", opening_balance: null, period_debit: null, period_credit: null, mapped_role: "gross_block", mapped_class_code: "PM" },
    { account_code: "5001", account_name: "Depreciation Expense", group_name: "Indirect expenses", closing_balance: "468575.34", opening_balance: null, period_debit: null, period_credit: null, mapped_role: null, mapped_class_code: null },
  ],
};

export const reconLine = (over: Partial<ReconLine> = {}): ReconLine => ({
  id: 1, check_code: "REGISTER_VS_LEDGER", asset_class_id: 10, subject_label: "PM - gross block", line_item: "gross_block", register_amount: "1898000.00",
  ledger_amount: "1598000.00", difference: "300000.00", status: "difference",
  message: "Register gross block exceeds the ledger by ₹3,00,000.00: register entries with no ledger support", finding_id: 2, finding_status: "open", finding_resolution_kind: null, ...over,
});

export const reconRun: ReconRun = {
  id: 7, fy_start_year: 2026, basis: "schedule_ii", status: "differences", tb_source: "fixture", tb_snapshot_ref: "fixture:DEMO-FA:FY2026-27:signed-off", tb_content_hash: "x",
  differences_count: 2, created_at: "2026-11-25T10:00:00Z", open_findings_now: 2,
  by_class: [
    { asset_class_id: 10, class_code: "PM", lines: [
      reconLine(),
      reconLine({ id: 2, line_item: "accumulated_depreciation", subject_label: "PM - accumulated depreciation", register_amount: "427844.75", ledger_amount: "427844.75", difference: "0.00", status: "matched", message: null, finding_id: null, finding_status: null }),
      reconLine({ id: 3, check_code: "CAPITALISATION_THRESHOLD", line_item: "addition", subject_label: "PM-002 - addition", register_amount: "8000.00", ledger_amount: null, difference: null, status: "flagged",
        message: "₹8,000.00 was capitalised but the capitalisation threshold is ₹10,000.00: possible revenue expenditure capitalised", finding_id: 3 }),
    ] },
    { asset_id: null, class_code: "ENTITY", asset_class_id: null, lines: [
      reconLine({ id: 4, check_code: "DEPRECIATION_RECOMPUTATION", asset_class_id: null, line_item: "depreciation_charge", subject_label: "Entity - depreciation charge", register_amount: "473575.34",
        ledger_amount: "468575.34", difference: "5000.00", message: "Recomputed depreciation exceeds the ledger charge by ₹5,000.00", finding_id: 4 }),
    ] },
  ] as ReconRun["by_class"],
};
