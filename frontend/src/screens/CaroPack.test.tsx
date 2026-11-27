import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CaroPack as Pack } from "../types";
import { mockApi, reply, renderWithSession } from "../test/fakeApi";
import CaroPack from "./CaroPack";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const clear = { status: "no_gaps_found" as const, missing: [], review: [] };
const pack = (over: Partial<Pack> = {}): Pack => ({
  entity_id: 1, fy_start_year: 2026, year_start: "2026-04-01", year_end: "2027-03-31", as_at: "2026-11-27", year_has_ended: false,
  basis: "ind_as", caro_status: "not_assessed", caro_basis: null, blocked_reason: null,
  proper_records: { status: "information_missing", missing: ["1 asset(s) are missing particulars."], review: [], ppe_assets: 2, ppe_with_gaps: 1,
    intangible_assets: 0, intangible_with_gaps: 0, reconciliation: null,
    gaps: [{ asset_id: 3, asset_code: "PM-002", description: "Small pump", category: "ppe", missing: ["where it is (location)"] }] },
  physical_verification: { ...clear, programmes: [], discrepancies: [] },
  title_deeds: { status: "points_to_review", missing: [], review: ["1 property(ies) are not held in the company's name."], immovable_classes: 1,
    properties: 1, held_in_company_name: 0, leased: 0, unanswered: [],
    rows: [{ asset_code: "BLD-1", description: "Factory building, Plot 12", gross_carrying_value: "5000000.00", held_in_name_of: "S. Rao",
      related_party: "Yes - director", period_held: "2020-04-01 to 2026-11-27 (6 years 7 months)", reason: "Registration pending" }] },
  revaluation: { ...clear, revalued_during_year: false, valuer_basis: null,
    report: { fy_start_year: 2026, fy_label: "2026-27", basis: "ind_as", revalued_during_year: false, classes: [], errors: [] } },
  benami: { status: "information_missing", missing: ["The company's representation on benami proceedings is not recorded for this year."], review: [], latest: null, history_count: 0 },
  ...over,
});

const open = (routes: Record<string, unknown> = {}) => {
  const m = mockApi({ "GET /api/caro-pack": pack(), ...routes });
  renderWithSession(<CaroPack />);
  return m;
};

describe("CARO 3(i) pack", () => {
  it("summarises the five questions and shows what is missing, without giving an audit answer", async () => {
    open();
    const summary = await screen.findByRole("table", { name: "CARO summary" });
    expect(within(summary).getAllByRole("row")).toHaveLength(6);
    expect(within(summary).getAllByText("Information missing")).toHaveLength(2);
    expect(within(summary).getByText("Points to review")).toBeInTheDocument();
    expect(screen.getByText("This is not the audit report")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Assets missing particulars" })).getByText("where it is (location)")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "CARO title deed table" })).getByText("Yes - director")).toBeInTheDocument();
  });

  it("asks for the figures on the other basis when it is chosen", async () => {
    const m = open({ "GET /api/caro-pack": (c: { query: URLSearchParams }) => pack({ basis: c.query.get("basis") === "schedule_ii" ? "schedule_ii" : "ind_as" }) });
    await userEvent.click(await screen.findByRole("button", { name: "Schedule II" }));
    await waitFor(() => expect(m.lastCall("GET", "/api/caro-pack")?.query.get("basis")).toBe("schedule_ii"));
    expect(await screen.findByRole("button", { name: "Schedule II", pressed: true })).toBeInTheDocument();
  });

  it("will not save a decision on CARO without its reason", async () => {
    const m = open({ "PUT /api/entities/1/caro-status": {} });
    await userEvent.click(await screen.findByRole("button", { name: "Change" }));
    await userEvent.selectOptions(screen.getByLabelText("CARO decision"), "applicable");
    const save = screen.getByRole("button", { name: "Save decision" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Reason for the decision"), "Public company, no exemption");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("PUT", "/api/entities/1/caro-status")).toHaveLength(1));
    expect(m.lastCall("PUT", "/api/entities/1/caro-status")?.body).toEqual({ caro_status: "applicable", caro_basis: "Public company, no exemption" });
  });

  it("shows no pack for an exempt company, only why", async () => {
    open({ "GET /api/caro-pack": pack({ caro_status: "exempt", caro_basis: "Small company", blocked_reason: "CARO is recorded as not applying to Demo: Small company",
      proper_records: null, physical_verification: null, title_deeds: null, revaluation: null, benami: null }) });
    expect(await screen.findByText("No CARO pack for this company")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "CARO summary" })).toBeNull();
    expect(screen.getByRole("button", { name: "Change" })).toBeInTheDocument(); // the decision can still be corrected
  });

  it("needs the details and the disclosure answer when there are benami proceedings", async () => {
    const m = open({ "POST /api/caro-benami": {} });
    await userEvent.click(await screen.findByRole("button", { name: "Record the representation" }));
    const save = screen.getByRole("button", { name: "Save representation" });
    await userEvent.selectOptions(screen.getByLabelText("Proceedings initiated or pending"), "yes");
    await userEvent.type(screen.getByLabelText("Representation reference"), "MRL para 9");
    await userEvent.type(screen.getByLabelText("Given by"), "A. Rao");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Details of the proceedings"), "Notice received on one plot");
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Disclosed in the financial statements"), "no");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/caro-benami")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/caro-benami")?.body).toMatchObject({ entity_id: 1, fy_start_year: 2026, has_proceedings: true,
      disclosed_in_financial_statements: false, representation_reference: "MRL para 9", represented_by: "A. Rao" });
  });

  it("gives a viewer nothing to change", async () => {
    localStorage.setItem("oak.userId", "3");
    open();
    await screen.findByRole("table", { name: "CARO summary" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Change" })).toBeNull());
    expect(screen.queryByRole("button", { name: "Record the representation" })).toBeNull();
  });

  it("shows the server's message when the pack cannot be prepared", async () => {
    open({ "GET /api/caro-pack": () => reply(422, { detail: "That financial year has not started" }) });
    expect(await screen.findByText("That financial year has not started")).toBeInTheDocument();
  });
});
