// Shapes of the data the backend sends. Every amount is a STRING such as "4550000.00" - never a JavaScript number.

export type Category = "ppe" | "intangible" | "rou";
export type BasisName = "schedule_ii" | "ind_as";

export interface Entity {
  id: number;
  code: string;
  name: string;
  framework: string;
  tax_regime: string;
  caro_status: string;
  financial_year_start_month: number;
  depreciation_convention: string;
  capitalisation_threshold: string | null;
  spine_ref: string | null;
}

export interface AssetClass { is_immovable: boolean; is_land: boolean;
  id: number;
  entity_id: number;
  code: string;
  name: string;
  asset_category: Category;
  schedule_ii_class_code: string | null;
  block_class_code: string | null;
}

export interface Basis {
  id: number;
  asset_id: number;
  basis: BasisName;
  method: string;
  useful_life_years: string | null;
  life_source: string;
  life_justification: string | null;
  residual: string;
  residual_justification: string | null;
  start_on: string | null;
  version: number;
}

export type ComponentState = "not_assessed" | "componentised" | "assessed_not_significant";

export interface Asset {
  id: number;
  entity_id: number;
  code: string;
  description: string;
  asset_class_id: number;
  asset_category: Category;
  location: string | null;
  quantity: string | null;
  split_on?: string | null;
  cost: string;
  invoice_ref: string | null;
  acquired_on: string | null;
  available_for_use_on: string | null;
  put_to_use_on: string | null;
  disposed_on: string | null;
  shift_type: string;
  is_additional_dep_eligible: boolean;
  schedule_ii_class_code: string | null;
  block_class_code: string | null;
  business_use_pct: string;
  is_component: boolean; parent_asset_id: number | null;
  component_state: ComponentState;
  component_basis: string | null;
  version: number;
  bases: Basis[];
  open_findings: number;
}

export interface YearLine { revaluation_change: string; impairment: string;
  fy_label: string;
  opening_wdv: string;
  additions: string;
  charge: string;
  disposals: string;
  consideration: string | null;
  book_gain_loss: string | null;
  closing_wdv: string;
  closing_cost: string;
  closing_accumulated: string;
  warnings: string[];
}

export interface BookRow {
  asset_id: number;
  asset_code: string;
  basis: BasisName | null;
  method: string | null;
  line: YearLine | null;
  error: string | null;
}

export interface EntityBook {
  fy_label: string;
  rows: BookRow[];
  assets_with_errors: number;
}

export type IndicatorCategory = "market_value_decline" | "adverse_environment" | "interest_rates" | "other_external"
  | "damage_or_obsolescence" | "change_in_use" | "poor_performance" | "other_internal";

export interface ImpairmentIndicator {
  id: number; asset_id: number; identified_on: string; category: IndicatorCategory; source: "external" | "internal"; description: string;
}

export interface ScanRow {
  asset_code: string; verified_by: string; verified_on: string; found: boolean; scan_reference: string; observed_location: string | null;
  observed_quantity: string | null; discrepancy_type: string | null; discrepancy_note: string | null;
}

export interface AssetEvent { is_registered_valuer: boolean | null; from_location?: string | null; to_location?: string | null; indicator_id?: number | null;
  id: number;
  asset_id: number;
  event_type: string;
  basis: string | null;
  occurred_on: string;
  available_for_use_on: string | null;
  amount: string;
  accumulated_depreciation: string | null;
  tax_adjustment: string;
  tax_adjustment_reason: string | null;
  consideration: string | null;
  supersedes_event_id: number | null;
  correction_reason: string | null;
  created_by: number | null;
  is_effective: boolean;
  superseded_by_event_id: number | null;
}

export interface RuleInfo {
  set_code: string;
  version_label: string;
  version_citation: string;
  effective_from: string;
  effective_to: string | null;
  class_code: string;
  description: string | null;
  rate_pct: string | null;
  life_years: string | null;
  citation: string;
  appendix_ref: string | null;
  verified: boolean;
}

export interface Block {
  id: number;
  entity_id: number;
  block_class_code: string;
  tax_year_start: number;
  rate_pct: string;
  rule_version_id: number;
  opening_wdv: string;
  additions_full: string;
  additions_half: string;
  deductions: string;
  additional_dep: string;
  additional_dep_brought_forward: string;
  additional_dep_deferred: string;
  depreciation: string | null;
  normal_depreciation: string | null;
  closing_wdv: string | null;
  version: number;
}

export interface AdditionLine {
  asset_id: number;
  asset_code: string;
  kind: string;
  cost: string;
  acquired_on: string | null;
  put_to_use_on: string;
  days_in_use: number;
  bucket: "full" | "half" | "outside_year";
  additional_eligible: boolean;
  additional_current: string;
  additional_deferred: string;
}

export interface DeductionLine {
  asset_id: number;
  asset_code: string;
  occurred_on: string;
  consideration: string;
}

export interface Figures {
  rate_pct: string;
  opening_wdv: string;
  additions_full: string;
  additions_half: string;
  consideration_total: string;
  deductions: string;
  excess_consideration: string;
  full_rate_pool: string;
  half_rate_pool: string;
  normal_depreciation_full: string;
  normal_depreciation_half: string;
  normal_depreciation: string;
  additional_current: string;
  additional_brought_forward: string;
  additional_claimed: string;
  additional_deferred: string;
  depreciation: string;
  closing_wdv: string;
}

export interface BlockCompute {
  block: Block;
  tax_year_label: string;
  opening_source: "prior_year_closing" | "entered";
  in_sync: boolean;
  figures: Figures;
  additions: AdditionLine[];
  deductions: DeductionLine[];
  not_yet_put_to_use: string[];
  citations: Record<string, string>;
  warnings: string[];
}

export interface EntityRecompute {
  tax_year_label: string;
  blocks: BlockCompute[];
  errors: { block_id: number; block_class_code: string; error: string }[];
  classes_without_block: Record<string, string[]>;
  assets_without_block_class: string[];
}

export interface Finding {
  id: number;
  finding_type: string;
  severity: "defect" | "warning";
  status: "open" | "resolved";
  subject_table: string;
  subject_id: number;
  message: string;
  details: Record<string, string> | null;
  created_at: string;
  resolved_at: string | null;
  resolution_kind: "fixed" | "explained" | null;
  resolution_note: string | null;
}

export type LedgerRole = "gross_block" | "accumulated_depreciation" | "depreciation_expense" | "disposal_proceeds" | "cwip" | "expense_review";

export interface TbLine {
  account_code: string;
  account_name: string;
  group_name: string;
  closing_balance: string;
  opening_balance: string | null;
  period_debit: string | null;
  period_credit: string | null;
  mapped_role: LedgerRole | null;
  mapped_class_code: string | null;
}

export interface TrialBalance {
  source: string;
  snapshot_ref: string;
  entity_ref: string;
  period_start: string;
  period_end: string;
  locked_at: string | null;
  content_hash: string;
  is_balanced: boolean;
  lines: TbLine[];
}

export interface Mapping {
  id: number;
  entity_id: number;
  account_code: string;
  account_name: string | null;
  role: LedgerRole;
  asset_class_id: number | null;
}

export interface ReconLine {
  id: number;
  check_code: string;
  asset_class_id: number | null;
  subject_label: string;
  line_item: string;
  register_amount: string | null;
  ledger_amount: string | null;
  difference: string | null;
  status: "matched" | "difference" | "flagged" | "unmapped" | "not_checked" | "explained";
  message: string | null;
  finding_id: number | null;
  finding_status: string | null;
  finding_resolution_kind: string | null;
}

export interface ReconRunSummary {
  id: number;
  fy_start_year: number;
  basis: BasisName;
  status: "clean" | "differences";
  tb_source: string;
  tb_snapshot_ref: string;
  tb_content_hash: string;
  differences_count: number;
  created_at: string;
}

export interface ReconRun extends ReconRunSummary {
  open_findings_now: number;
  by_class: { asset_class_id: number | null; class_code: string; lines: ReconLine[] }[];
}



export interface ComponentPolicy {
  id: number; entity_id: number; asset_class_id: number; effective_from: string; cost_threshold: string;
  part_pct_guidance: string | null; note: string | null;
}

export interface ComponentShare { asset_id: number; code: string; description: string; cost: string; share_pct: string; disposed_on: string | null }

export interface ComponentRow {
  asset_id: number; code: string; description: string; asset_class_id: number; class_code: string; component_state: ComponentState;
  component_basis: string | null; check: "not_configured" | "below_threshold" | "needs_assessment" | "assessed" | "disposed" | "not_applicable";
  main_part_cost: string; whole_cost: string; cost_threshold: string | null; part_pct_guidance: string | null;
  policy_effective_from: string | null; components: ComponentShare[]; assessed_cost: string | null;
  cost_changed_since_assessment: boolean; finding_id: number | null;
}

export interface ComponentStatus {
  entity_id: number; as_on: string; needs_assessment: number; not_configured: number; not_configured_classes: string[]; rows: ComponentRow[];
}

export interface ComponentAssessment {
  id: number; asset_id: number; state: ComponentState; basis_text: string | null; assessed_on: string; whole_cost: string; cost_threshold: string | null;
}

export type DiscrepancyType = "missing" | "location" | "quantity" | "condition" | "other";
export type Materiality = "not_decided" | "material" | "not_material";
export type TreatmentStatus = "in_progress" | "dealt_with";

export interface Programme { id: number; entity_id: number; name: string; cycle_start: string; cycle_months: number; cycle_end: string; note: string | null }

export interface VerificationRecord {
  id: number; item_id: number; verified_by: string; verified_on: string; found: boolean; observed_location: string | null;
  observed_quantity: string | null; discrepancy_type: DiscrepancyType | null; discrepancy_note: string | null; evidence: string | null;
  register_location: string | null; register_quantity: string | null; correction_reason: string | null;
  source?: "manual" | "scan"; scan_reference?: string | null;
}

export interface Treatment {
  id: number; verification_id: number; materiality: Materiality; status: TreatmentStatus; action_note: string; books_adjusted: boolean; treated_on: string;
}

export interface VerificationItem {
  item_id: number; asset_id: number; asset_code: string; description: string; asset_category: string; class_code: string;
  location: string | null; quantity: string | null; whole_cost: string; planned_by: string | null;
  status: "pending" | "overdue" | "verified" | "open_discrepancy" | "dealt_with" | "disposed_unverified";
  late: boolean; records_count: number; record: VerificationRecord | null; treatment: Treatment | null;
}

export interface VerificationCandidate {
  asset_id: number; asset_code: string; description: string; class_code: string; location: string | null; whole_cost: string; last_verified_on: string | null;
}

export interface CoverageFigure { count: number; cost: string }

export interface VerificationReport {
  programme: Programme; as_on: string; long_cycle: boolean; required: CoverageFigure; verified_in_cycle: CoverageFigure;
  verified_late: CoverageFigure; plan_coverage_pct: string | null; plan_coverage_cost_pct: string | null; register_total: CoverageFigure;
  register_verified_in_cycle: CoverageFigure; register_coverage_pct: string | null; register_coverage_cost_pct: string | null;
  open_discrepancies: number; ppe_facts: Record<string, number>; items: VerificationItem[]; not_selected: VerificationCandidate[];
}

export interface VerificationHistoryEntry { record: VerificationRecord; treatments: Treatment[] }

export interface RevaluedAsset {
  asset_id: number; asset_code: string; occurred_on: string; change: string; new_amount: string; registered_valuer: boolean | null;
  valuer: string | null; valuer_registration: string | null;
}

export interface ClassRevaluation {
  asset_class_id: number; class_code: string; class_name: string; category: string; revalued: RevaluedAsset[]; opening_ncv: string;
  closing_ncv: string; increases: string; decreases: string; net_change: string; impairment: string; pct_of_opening: string | null;
  pct_of_closing: string | null; meets_on_opening: boolean; meets_on_closing: boolean; meets_threshold: boolean; only_gross_meets: boolean;
}

export interface RevaluationReport {
  fy_start_year: number; fy_label: string; basis: string; revalued_during_year: boolean; classes: ClassRevaluation[]; errors: string[];
}

export interface TitleDeed {
  id: number; asset_id: number; property_description: string; is_lessee_property: boolean; lease_reference: string | null;
  held_in_company_name: boolean | null; title_holder: string | null; related_party: string | null; held_since: string | null;
  reason: string | null; in_dispute: boolean; dispute_note: string | null; bs_line_item: string | null;
}

export interface TitleDeedReport {
  fy_start_year: number; basis: string; as_at: string; unanswered: string[];
  properties: { asset_id: number; asset_code: string; description: string; class_code: string; gross_carrying_value: string; value_note: string | null; answer: TitleDeed | null }[];
  caro_rows: { asset_code: string; description: string; gross_carrying_value: string; held_in_name_of: string; related_party: string; period_held: string; reason: string }[];
  schedule_iii_rows: { asset_code: string; bs_line_item: string; description: string; gross_carrying_value: string; held_in_name_of: string; related_party: string; held_since: string; reason: string }[];
}

export interface AssetBook { asset_id: number; fy_label: string; bases: { basis: BasisName; line: YearLine }[] }

export type CwipKind = "ppe" | "intangible";
export type CwipEventType = "spend" | "suspend" | "resume" | "estimate" | "capitalise" | "write_off";
export type AgeingBasis = "spend_date" | "project_start";

export interface CwipBuckets { under_1: string; years_1_2: string; years_2_3: string; over_3: string; total: string }

export interface CwipProjectRow {
  id: number; entity_id: number; kind: CwipKind; code: string; name: string; started_on: string; original_plan_cost: string;
  planned_completion: string; state: "in_progress" | "suspended" | "capitalised" | "written_off"; cost_to_date: string; balance: string;
  overdue: boolean; over_cost: boolean; expected_completion: string | null; expected_cost: string | null; closed_on: string | null;
  linked_asset_id: number | null; linked_asset_code: string | null; linked_asset_cost: string | null; events_count: number;
}

export interface CwipAgeingTable { kind: CwipKind; basis: AgeingBasis; rows: { status: "in_progress" | "suspended" | "total"; amounts: CwipBuckets }[] }

export interface CwipCompletionRow {
  code: string; name: string; kind: CwipKind; status: string; overdue: boolean; over_cost: boolean; original_plan_cost: string;
  planned_completion: string; expected_completion: string | null; bucket: string | null; amounts: CwipBuckets;
}

export interface CwipReport {
  fy_start_year: number; as_at: string; balance_ppe: string; balance_intangible: string; balance_total: string; projects: CwipProjectRow[];
  ageing: CwipAgeingTable[]; completion_schedule: CwipCompletionRow[]; not_estimated: string[];
}

export interface CwipEvent {
  id: number; cwip_id: number; event_type: CwipEventType; occurred_on: string; amount: string | null; expected_completion: string | null;
  expected_cost: string | null; asset_id: number | null; note: string | null; supersedes_event_id: number | null; is_void: boolean;
  correction_reason: string | null; is_effective: boolean; superseded_by_event_id: number | null;
}

export interface BasisRevision {
  id: number; basis: BasisName; kind: "estimate" | "correction" | "split"; effective_from: string | null; previous_method: string;
  previous_useful_life_years: string | null; previous_residual: string; method: string; useful_life_years: string | null; residual: string; reason: string;
}

export interface BasisReviewReport {
  basis?: BasisName; fy_start_year: number; year_start: string; year_end: string; year_has_ended: boolean; due: number; pending: number;
  rows: { asset_id: number; asset_code: string; description: string; method: string; useful_life_years: string | null; residual: string;
    changed_in_year: boolean; reviewed_on: string | null; reviewed_by: string | null; note: string | null }[];
}

export type CaroStatus = "applicable" | "exempt" | "not_assessed";
export type LimbStatus = "information_missing" | "points_to_review" | "no_gaps_found";
export interface CaroLimb { status: LimbStatus; missing: string[]; review: string[] }

export interface CaroBenamiEntry {
  id: number; fy_start_year: number; has_proceedings: boolean; proceedings_details: string | null;
  disclosed_in_financial_statements: boolean | null; representation_reference: string; represented_by: string; represented_on: string;
  document?: { file_name: string; content_type: string; size_bytes: number; sha256: string } | null;
}

export interface CaroPack {
  entity_id: number; fy_start_year: number; year_start: string; year_end: string; as_at: string; year_has_ended: boolean;
  basis: BasisName; caro_status: CaroStatus; caro_basis: string | null; blocked_reason: string | null;
  proper_records: (CaroLimb & {
    ppe_assets: number; ppe_with_gaps: number; intangible_assets: number; intangible_with_gaps: number;
    gaps: { asset_id: number; asset_code: string; description: string; category: string; missing: string[] }[];
    reconciliation: { id: number; status: string; differences_count: number; tb_snapshot_ref: string; created_at: string } | null;
  }) | null;
  physical_verification: (CaroLimb & {
    programmes: { programme_id: number; name: string; cycle_start: string; cycle_end: string; cycle_months: number;
      ppe: Record<string, number>; overdue: string[]; pending: string[] }[];
    discrepancies: { programme: string; asset_code: string; kind: string; found_note: string; verified_on: string; materiality: string;
      dealt_with: boolean; action_note: string | null; books_adjusted: boolean }[];
  }) | null;
  title_deeds: (CaroLimb & {
    immovable_classes: number; properties: number; held_in_company_name: number; leased: number; unanswered: string[];
    rows: TitleDeedReport["caro_rows"];
  }) | null;
  revaluation: (CaroLimb & { revalued_during_year: boolean; valuer_basis: string | null; report: RevaluationReport }) | null;
  benami: (CaroLimb & { latest: CaroBenamiEntry | null; history_count: number }) | null;
}

export type AssetCategory3 = "ppe" | "rou" | "intangible";
export interface Movement {
  assets: number; gross_opening: string; additions: string; gross_revaluation: string; gross_disposals: string; gross_closing: string;
  accumulated_opening: string; charge: string; impairment: string; accumulated_disposals: string; accumulated_revaluation: string;
  accumulated_closing: string; net_opening: string; net_closing: string;
}
export interface PpeCategoryNote {
  category: AssetCategory3;
  classes: { asset_class_id: number; class_code: string; class_name: string; current: Movement; previous: Movement; previous_source?: string | null }[];
  total_current: Movement; total_previous: Movement;
}
export interface ScheduleIII {
  entity_id: number; fy_start_year: number; fy_label: string; previous_fy_label: string; year_end: string; as_at: string;
  year_has_ended: boolean; basis: BasisName; statements_basis: BasisName; framework: string; open_points: string[];
  ppe_note: {
    categories: PpeCategoryNote[];
    left_out: { year: "current" | "previous"; asset_id: number; asset_code: string; description: string; class_code: string; recorded_cost: string; reason: string }[];
    problems: string[];
  };
  cwip: CwipReport; cwip_previous: CwipReport;
  title_deeds: { as_at: string; immovable_classes: number; properties: number; unanswered: string[]; rows: TitleDeedReport["schedule_iii_rows"]; disputes: string[] };
}

export interface DeferredTaxRate { id: number; fy_start_year: number; rate_pct: string; reason: string }
export interface DeferredTaxPosition {
  book: string | null; tax: string | null; difference: string | null; rate_pct: string | null; deferred_tax: string | null;
  liabilities: string | null; assets: string | null;
}
export interface DeferredTaxLine {
  block_class_code: string;
  classes: { class_code: string; class_name: string; book_opening: string; book_closing: string }[];
  assets: { asset_id: number; asset_code: string; description: string; class_code: string; book_opening: string | null; book_closing: string | null; note: string | null }[];
  tax: { block_id: number; rate_pct: string; opening_wdv: string; additions_full: string; additions_half: string; deductions: string;
    depreciation: string; closing_wdv: string; additions_by: string[]; sales_by: string[]; warnings: string[] } | null;
  book_opening: string | null; book_closing: string | null; opening_difference: string | null; closing_difference: string | null;
  deferred_tax: string | null; problems: string[];
}
export interface DeferredTaxOutside { asset_id: number; asset_code: string; description: string; class_code: string; book_value: string | null; reason: string }
export interface DeferredTaxBridge {
  entity_id: number; fy_start_year: number; fy_label: string; previous_fy_label: string; year_end: string; year_has_ended: boolean;
  basis: BasisName; lines: DeferredTaxLine[]; not_compared: DeferredTaxOutside[]; not_in_use: DeferredTaxOutside[];
  opening: DeferredTaxPosition; closing: DeferredTaxPosition;
  movement: { amount: string; from_difference: string; from_rate: string } | null;
  rate: DeferredTaxRate | null; previous_rate: DeferredTaxRate | null; open_points: string[];
}

