import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Programme, VerificationItem, VerificationReport } from "../types";
import { mockApi, renderWithSession } from "../test/fakeApi";
import { AddAssets, ProgrammeForm, RecordResult, TreatmentForm } from "./VerificationForms";
import VerificationScreen from "./VerificationScreen";

const programme: Programme = { id: 3, entity_id: 1, name: "Verification 2026-27", cycle_start: "2026-04-01", cycle_months: 12, cycle_end: "2027-03-31", note: null };
const record = { id: 8, item_id: 12, verified_by: "R. Kumar", verified_on: "2026-11-01", found: false, observed_location: null, observed_quantity: null,
  discrepancy_type: "missing" as const, discrepancy_note: "Not at the recorded location", evidence: null, register_location: "Plant 1", register_quantity: "1.000", correction_reason: null };
const item = (over: Partial<VerificationItem> = {}): VerificationItem => ({
  item_id: 11, asset_id: 1, asset_code: "PM-001", description: "CNC lathe", asset_category: "ppe", class_code: "PM", location: "Plant 1", quantity: "1.000",
  whole_cost: "1000000.00", planned_by: null, status: "pending", late: false, records_count: 0, record: null, treatment: null, ...over,
});
const missing = item({ item_id: 12, asset_code: "PM-002", status: "open_discrepancy", records_count: 1, record });
const report: VerificationReport = {
  programme, as_on: "2026-11-26", long_cycle: false, required: { count: 2, cost: "1008000.00" }, verified_in_cycle: { count: 1, cost: "8000.00" },
  verified_late: { count: 0, cost: "0.00" }, plan_coverage_pct: "50.00", plan_coverage_cost_pct: "0.79", register_total: { count: 3, cost: "1508000.00" },
  register_verified_in_cycle: { count: 1, cost: "8000.00" }, register_coverage_pct: "33.33", register_coverage_cost_pct: "0.53", open_discrepancies: 1,
  ppe_facts: { in_register: 3, selected: 2, verified_in_cycle: 1, discrepancies: 1, material: 0, not_material: 0, materiality_not_decided: 1, material_dealt_with: 0, material_open: 0, books_adjusted: 0 },
  items: [item(), missing],
  not_selected: [{ asset_id: 3, asset_code: "OLD-001", description: "Boiler", class_code: "PM", location: "Plant 2", whole_cost: "500000.00", last_verified_on: null }],
};
const routes = () => ({ "GET /api/verification/programmes": [programme], "GET /api/verification/programmes/3": report });

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Screen 4: verification", () => {
  it("shows coverage by count and cost, the CARO facts and what is left out", async () => {
    mockApi(routes());
    renderWithSession(<VerificationScreen />);
    expect(await screen.findByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    expect(screen.getByText(/₹10,08,000.00/)).toBeInTheDocument();
    expect(screen.getByText("Facts for CARO 3(i)(b)")).toBeInTheDocument();
    expect(screen.getByText("1 physical asset(s) are not in this programme")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Verification items" });
    expect(within(table).getByText("Discrepancy open", { selector: ".badge" })).toBeInTheDocument();
    expect(within(table).getByText(/Not at the recorded location/)).toBeInTheDocument();
  });

  it("offers Remove only while nothing is recorded, and Treat only for a discrepancy", async () => {
    mockApi(routes());
    renderWithSession(<VerificationScreen />);
    expect(await screen.findByRole("button", { name: "Remove PM-001" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove PM-002" })).toBeNull();
    expect(screen.getByRole("button", { name: "Treat PM-002" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Treat PM-001" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete programme" })).toBeNull();
  });

  it("lets a viewer look but not change", async () => {
    localStorage.setItem("oak.userId", "3");
    mockApi(routes());
    renderWithSession(<VerificationScreen />);
    await screen.findByRole("table", { name: "Verification items" });
    expect(screen.getByRole("button", { name: "+ New programme" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Record PM-001" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Treat PM-002" })).toBeNull();
    expect(screen.getByRole("button", { name: "History of PM-002" })).toBeInTheDocument();
  });

  it("has no default cycle length and warns above 36 months", async () => {
    const m = mockApi({ "POST /api/verification/programmes": programme });
    const done = vi.fn();
    renderWithSession(<ProgrammeForm onDone={done} />);
    const create = screen.getByRole("button", { name: "Create programme" });
    expect(screen.getByLabelText("Cycle length in months")).toHaveValue("");
    expect(create).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Cycle length in months"), "48");
    expect(screen.getByText(/longer than 36 months/)).toBeInTheDocument();
    await waitFor(() => expect(create).toBeEnabled());
    await userEvent.click(create);
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(m.lastCall("POST", "/api/verification/programmes")?.body).toMatchObject({ cycle_months: 48, cycle_start: "2026-04-01" });
  });

  it("selects assets and sends their ids", async () => {
    const m = mockApi({ "POST /api/verification/programmes/3/items": { added: 1 } });
    const done = vi.fn();
    renderWithSession(<AddAssets programme={programme} candidates={report.not_selected} onDone={done} />);
    expect(screen.getByText("Never recorded")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Select all shown"));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 asset(s)" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(m.lastCall("POST", "/api/verification/programmes/3/items")?.body).toEqual({ asset_ids: [3], planned_by: null });
  });

  it("will not save a different location without calling it a discrepancy", async () => {
    const m = mockApi({ "POST /api/verification/items/11/verifications": record });
    renderWithSession(<RecordResult item={item()} onDone={() => {}} />);
    const save = screen.getByRole("button", { name: "Save record" });
    await userEvent.type(screen.getByLabelText("Checked by"), "A. Rao");
    await waitFor(() => expect(save).toBeEnabled());
    await userEvent.type(screen.getByLabelText("Location seen"), "Plant 2");
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Discrepancy"), "location");
    await userEvent.type(screen.getByLabelText("Discrepancy description"), "Moved without a transfer note");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/verification/items/11/verifications")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/verification/items/11/verifications")?.body).toMatchObject({
      verified_by: "A. Rao", found: true, observed_location: "Plant 2", discrepancy_type: "location", correction_reason: null });
  });

  it("sends 'missing' for an asset not found, and asks why when correcting", async () => {
    const m = mockApi({ "POST /api/verification/items/12/verifications": record });
    renderWithSession(<RecordResult item={missing} onDone={() => {}} />);
    await userEvent.type(screen.getByLabelText("Checked by"), "A. Rao");
    await userEvent.selectOptions(screen.getByLabelText("Was it found"), "no");
    await userEvent.type(screen.getByLabelText("Discrepancy description"), "Still cannot be traced");
    const save = screen.getByRole("button", { name: "Save correction" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Correction reason"), "Second search carried out");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/verification/items/12/verifications")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/verification/items/12/verifications")?.body).toMatchObject({ found: false, discrepancy_type: "missing", observed_location: null });
  });

  it("needs a materiality decision before 'dealt with'", async () => {
    const m = mockApi({ "POST /api/verification/items/12/treatments": {} });
    renderWithSession(<TreatmentForm item={missing} onDone={() => {}} />);
    await userEvent.type(screen.getByLabelText("What was done"), "Traced to Plant 2 and register updated");
    await userEvent.selectOptions(screen.getByLabelText("Treatment status"), "dealt_with");
    const save = screen.getByRole("button", { name: "Save treatment" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Materiality"), "not_material");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/verification/items/12/treatments")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/verification/items/12/treatments")?.body).toMatchObject({ materiality: "not_material", status: "dealt_with", books_adjusted: false });
  });
});
