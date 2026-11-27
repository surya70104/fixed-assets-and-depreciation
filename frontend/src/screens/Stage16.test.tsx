import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { asset, classPM } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import type { CaroPack, ScheduleIII, VerificationItem } from "../types";
import AssetDetail from "./AssetDetail";
import { IndicatorPanel, ParticularsForm, SplitPanel } from "./AssetExtras";
import CaroBenami from "./CaroBenami";
import ComparativeForm, { closingFigures } from "./ComparativeForm";
import { parseScanCsv, splitCsv } from "./scanCsv";
import ScanImport from "./ScanImport";
import { RecordResult } from "./VerificationForms";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

// ------------------------------------------------------------------------------------------------ transfers -----------
describe("transfers on the asset screen", () => {
  it("asks where the asset moved to and sends no amount or consideration", async () => {
    const m = mockApi({
      "GET /api/assets/1": asset(), "GET /api/assets/1/events": [], "GET /api/findings": [], "GET /api/asset-classes": [classPM],
      "GET /api/assets/1/basis-revisions": [], "GET /api/assets/1/impairment-indicators": [], "POST /api/assets/1/events": {},
      "GET /api/component-status": { rows: [], not_configured: [] }, "GET /api/assets/1/component-assessments": [],
    });
    renderWithSession(<AssetDetail assetId={1} onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Record event" }));
    const form = screen.getByRole("form", { name: "Record event" });
    await userEvent.selectOptions(within(form).getByLabelText("Event type"), "transfer");
    await userEvent.type(within(form).getByLabelText("Event date"), "2026-09-01");
    expect(within(form).queryByLabelText("Consideration")).toBeNull();
    const save = within(form).getByRole("button", { name: "Record event" });
    expect(save).toBeDisabled();
    await userEvent.type(within(form).getByLabelText("Moved to"), " Plant 2 ");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/assets/1/events")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets/1/events")?.body).toEqual({ event_type: "transfer", occurred_on: "2026-09-01", to_location: "Plant 2" });
  });
});

// ------------------------------------------------------------------------------------------------ particulars, split --
describe("particulars not recorded", () => {
  it("shows nothing when both are recorded", () => {
    renderWithSession(<ParticularsForm asset={asset()} onSaved={() => {}} />);
    expect(screen.queryByText("Particulars not recorded")).toBeNull();
  });

  it("asks only for what is missing and never assumes a quantity", async () => {
    const m = mockApi({ "PATCH /api/assets/1/particulars": asset() });
    renderWithSession(<ParticularsForm asset={asset({ quantity: null })} onSaved={() => {}} />);
    expect(screen.queryByLabelText("Location to record")).toBeNull();
    const field = screen.getByLabelText("Quantity to record");
    expect(field).toHaveValue("");
    await userEvent.type(field, "4");
    await userEvent.click(screen.getByRole("button", { name: "Save particulars" }));
    await waitFor(() => expect(m.callsTo("PATCH", "/api/assets/1/particulars")).toHaveLength(1));
    expect(m.lastCall("PATCH", "/api/assets/1/particulars")?.body).toEqual({ quantity: "4", location: null });
  });
});

describe("splitting an asset", () => {
  it("will not let the parts take the whole cost, then sends them with any own life", async () => {
    const m = mockApi({ "POST /api/assets/1/split": { asset: asset(), parts: [] } });
    const saved = vi.fn();
    renderWithSession(<SplitPanel asset={asset()} onSaved={saved} />);
    await userEvent.click(screen.getByRole("button", { name: "Split this asset" }));
    await userEvent.type(screen.getByLabelText("Split reason"), "Engine cost per supplier break-up");
    await userEvent.type(screen.getByLabelText("Part 1 code"), "PM-ENG");
    await userEvent.type(screen.getByLabelText("Part 1 description"), "Engine");
    const cost = screen.getByLabelText("Part 1 cost");
    await userEvent.type(cost, "10,00,000.00");
    const submit = screen.getByRole("button", { name: /Split as at/ });
    expect(submit).toBeDisabled();
    expect(screen.getByText(/the main part keeps the rest/)).toBeInTheDocument();
    await userEvent.clear(cost);
    await userEvent.type(cost, "3,00,000.00");
    await userEvent.type(screen.getByLabelText("Part 1 life schedule_ii"), "8");
    expect(screen.getByText(/A split cannot be undone/)).toBeInTheDocument();
    await userEvent.click(submit);
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(m.lastCall("POST", "/api/assets/1/split")?.body).toEqual({
      split_on: "2026-04-01", reason: "Engine cost per supplier break-up",
      parts: [{ code: "PM-ENG", description: "Engine", cost: "300000.00", lives: [{ basis: "schedule_ii", useful_life_years: "8", justification: null }] }],
    });
  });
});

// ------------------------------------------------------------------------------------------------ indicators ----------
describe("impairment indicators", () => {
  it("logs an indicator with its kind and says it calculates nothing", async () => {
    const m = mockApi({ "POST /api/assets/1/impairment-indicators": {} });
    renderWithSession(<IndicatorPanel assetId={1} indicators={[]} error={undefined} onSaved={() => {}} />);
    expect(screen.getByText(/does not work out a recoverable amount/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Log an indicator" }));
    const save = screen.getByRole("button", { name: "Save indicator" });
    await userEvent.type(screen.getByLabelText("Indicator description"), "Fire damaged the drive end");
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Indicator kind"), "damage_or_obsolescence");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/assets/1/impairment-indicators")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets/1/impairment-indicators")?.body).toMatchObject({ category: "damage_or_obsolescence" });
  });
});

// ------------------------------------------------------------------------------------------------ scans ---------------
const HEADER = "asset_code,verified_by,verified_on,found,scan_reference,observed_location";

describe("reading scanned results", () => {
  it("handles quotes, Windows line ends, a byte-order mark and blank lines", () => {
    expect(splitCsv('﻿a,b\r\n"x, y","say ""hi"""\r\n\r\n')).toEqual([["a", "b"], ["x, y", 'say "hi"']]);
  });

  it("turns rows into results", () => {
    const { rows, problems } = parseScanCsv(`${HEADER}\nPM-001,R. Kumar,2026-11-01,yes,TAG-1,"Plant 2, bay 4"\nPM-002,R. Kumar,2026-11-01,NO,TAG-2,`);
    expect(problems).toEqual([]);
    expect(rows[0]).toMatchObject({ asset_code: "PM-001", found: true, observed_location: "Plant 2, bay 4", observed_quantity: null });
    expect(rows[1]).toMatchObject({ found: false, observed_location: null });
  });

  it.each([
    ["asset_code,found\nA,yes", "must name these columns"],
    [`${HEADER},colour\nA,B,2026-11-01,yes,T,x,red`, "Unknown column"],
    [`${HEADER}\nA,B,01/11/2026,yes,T,x`, "YYYY-MM-DD"],
    [`${HEADER}\nA,B,2026-11-01,maybe,T,x`, "yes or no"],
    [`${HEADER}\nA,B,2026-11-01,yes,,x`, "scan_reference is empty"],
    [`${HEADER}\nA,B,2026-11-01,yes,T`, "5 values"],
    [HEADER, "no row"],
  ])("refuses %j", (text, needle) => {
    const { rows, problems } = parseScanCsv(text);
    expect(rows).toEqual([]);
    expect(problems.join(" ")).toContain(needle);
  });

  it("imports the rows it read and reports how many differ", async () => {
    const m = mockApi({ "POST /api/verification/programmes/3/scan-results": { recorded: 1, discrepancies: 1 } });
    const programme = { id: 3, entity_id: 1, name: "P", cycle_start: "2026-04-01", cycle_months: 12, cycle_end: "2027-03-31", note: null };
    renderWithSession(<ScanImport programme={programme} onDone={() => {}} />);
    expect(screen.getByRole("button", { name: "Import 0 row(s)" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Scanned results"), `${HEADER}\nPM-001,R. Kumar,2026-11-01,yes,TAG-1,Yard`);
    await userEvent.click(screen.getByRole("button", { name: "Import 1 row(s)" }));
    expect(await screen.findByText("1 scanned result(s) recorded")).toBeInTheDocument();
    expect(m.lastCall("POST", "/api/verification/programmes/3/scan-results")?.body?.rows).toHaveLength(1);
  });

  it("needs a reference for a single scanned result, and compares no quantity that was never recorded", async () => {
    const m = mockApi({ "POST /api/verification/items/11/verifications": {} });
    const item: VerificationItem = { item_id: 11, asset_id: 1, asset_code: "PM-001", description: "CNC lathe", asset_category: "ppe", class_code: "PM",
      location: "Plant 1", quantity: null, whole_cost: "1000000.00", planned_by: null, status: "pending", late: false, records_count: 0, record: null, treatment: null };
    renderWithSession(<RecordResult item={item} onDone={() => {}} />);
    await userEvent.type(screen.getByLabelText("Checked by"), "A. Rao");
    await userEvent.type(screen.getByLabelText("Quantity seen"), "5");
    await userEvent.selectOptions(screen.getByLabelText("How it was checked"), "scan");
    const save = screen.getByRole("button", { name: "Save record" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Scan reference"), "TAG-9");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/verification/items/11/verifications")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/verification/items/11/verifications")?.body).toMatchObject({ source: "scan", scan_reference: "TAG-9", discrepancy_type: null });
  });
});

// ------------------------------------------------------------------------------------------------ benami document -----
describe("the benami representation document", () => {
  const limb: NonNullable<CaroPack["benami"]> = { status: "information_missing", missing: [], review: [], latest: null, history_count: 0 };

  async function fill() {
    await userEvent.click(screen.getByRole("button", { name: "Record the representation" }));
    await userEvent.selectOptions(screen.getByLabelText("Proceedings initiated or pending"), "no");
    await userEvent.type(screen.getByLabelText("Representation reference"), "MRL para 9");
    await userEvent.type(screen.getByLabelText("Given by"), "A. Rao");
  }

  it("sends the chosen file as base64", async () => {
    const m = mockApi({ "POST /api/caro-benami": {} });
    renderWithSession(<CaroBenami limb={limb} entityId={1} fy={2026} onSaved={() => {}} />);
    await fill();
    await userEvent.upload(screen.getByLabelText("Representation document"), new File(["%PDF-1.4 x"], "letter.pdf", { type: "application/pdf" }));
    await userEvent.click(screen.getByRole("button", { name: "Save representation" }));
    await waitFor(() => expect(m.callsTo("POST", "/api/caro-benami")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/caro-benami")?.body?.document).toEqual({ file_name: "letter.pdf", content_base64: btoa("%PDF-1.4 x") });
  });

  it("says when no document is attached", () => {
    const latest = { id: 4, fy_start_year: 2026, has_proceedings: false, proceedings_details: null, disclosed_in_financial_statements: null,
      representation_reference: "MRL", represented_by: "A. Rao", represented_on: "2026-11-01", document: null };
    renderWithSession(<CaroBenami limb={{ ...limb, latest, history_count: 1 }} entityId={1} fy={2026} onSaved={() => {}} />);
    expect(screen.getByText("Document attached").nextSibling).toHaveTextContent("None");
  });
});

// ------------------------------------------------------------------------------------------------ comparative ---------
describe("last year's figures typed in", () => {
  const amounts = {
    gross_opening: "500000", additions: "0", gross_revaluation: "-1000", gross_disposals: "0", gross_closing: "499000",
    accumulated_opening: "206666.67", charge: "33333.33", impairment: "0", accumulated_disposals: "0", accumulated_revaluation: "0", accumulated_closing: "240000",
  };

  it("adds up in exact paise", () => {
    expect(closingFigures(amounts)).toEqual({ gross: "499000.00", accumulated: "240000.00" });
    expect(closingFigures({ ...amounts, charge: "0.10", accumulated_opening: "0.20" }).accumulated).toBe("0.30");
  });

  it("will not send figures that do not add up", async () => {
    const m = mockApi({ "GET /api/asset-classes": [classPM], "POST /api/comparatives": {} });
    const data = { fy_start_year: 2026, previous_fy_label: "2025-26" } as ScheduleIII;
    renderWithSession(<ComparativeForm data={data} entityId={1} basis="ind_as" onSaved={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Type in a class" }));
    await screen.findByRole("option", { name: /PM: Plant and machinery/ });
    await userEvent.selectOptions(screen.getByLabelText("Comparative class"), "10");
    const labels = ["Gross: opening", "Gross: additions", "Gross: revaluation (+/-)", "Gross: disposals", "Gross: closing", "Accumulated: opening",
      "Depreciation for the year", "Impairment", "Accumulated: on disposals", "Accumulated: removed on revaluation", "Accumulated: closing"];
    const values = Object.values(amounts);
    for (let i = 0; i < labels.length; i++) await userEvent.type(screen.getByLabelText(labels[i]), values[i]);
    await userEvent.type(screen.getByLabelText("Comparative source"), "Signed accounts 2025-26, note 3");
    const closing = screen.getByLabelText("Gross: closing");
    await userEvent.clear(closing);
    await userEvent.type(closing, "500000");
    const save = screen.getByRole("button", { name: "Save figures" });
    expect(save).toBeDisabled();
    expect(screen.getByText(/gross amounts add up to 499000.00/)).toBeInTheDocument();
    await userEvent.clear(closing);
    await userEvent.type(closing, "499000");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/comparatives")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/comparatives")?.body).toMatchObject({ fy_start_year: 2025, basis: "ind_as", asset_class_id: 10, gross_revaluation: "-1000" });
  });
});
