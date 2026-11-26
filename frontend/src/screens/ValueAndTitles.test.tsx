import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ClassRevaluation, RevaluationReport, TitleDeedReport } from "../types";
import { asset, classPM, event, yearLine } from "../test/fixtures";
import { mockApi, renderWithSession } from "../test/fakeApi";
import AssetDetail from "./AssetDetail";
import TitleDeedPanel from "./TitleDeedPanel";
import ValueAndTitles from "./ValueAndTitles";

const result: ClassRevaluation = {
  asset_class_id: 10, class_code: "PM", class_name: "Plant and machinery", category: "ppe", opening_ncv: "1800000.00", closing_ncv: "1757333.33",
  increases: "177000.00", decreases: "0.00", net_change: "177000.00", impairment: "0.00", pct_of_opening: "9.83", pct_of_closing: "10.07",
  meets_on_opening: false, meets_on_closing: true, meets_threshold: true, only_gross_meets: false,
  revalued: [{ asset_id: 1, asset_code: "PM-001", occurred_on: "2026-10-01", change: "177000.00", new_amount: "1077000.00", registered_valuer: false, valuer: null, valuer_registration: null }],
};
const reval: RevaluationReport = { fy_start_year: 2026, fy_label: "2026-27", basis: "ind_as", revalued_during_year: true, classes: [result], errors: [] };
const deeds: TitleDeedReport = {
  fy_start_year: 2026, basis: "ind_as", as_at: "2026-11-26", unanswered: ["BLD-2"],
  properties: [{ asset_id: 5, asset_code: "BLD-1", description: "Factory", class_code: "BLD", gross_carrying_value: "5000000.00", value_note: null, answer: null }],
  caro_rows: [{ asset_code: "BLD-1", description: "Factory building", gross_carrying_value: "5000000.00", held_in_name_of: "S. Rao", related_party: "Yes - director", period_held: "2020-04-01 to 2026-11-26 (6 years 7 months)", reason: "Registration pending" }],
  schedule_iii_rows: [{ asset_code: "BLD-1", bs_line_item: "PPE line", description: "Factory building", gross_carrying_value: "5000000.00", held_in_name_of: "S. Rao", related_party: "Yes - director", held_since: "2020-04-01", reason: "Registration pending" }],
};

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Revaluation and title deeds report", () => {
  const routes = () => ({ "GET /api/revaluation-report": reval, "GET /api/title-deeds": deeds });

  it("shows both bases of the 10% test, the valuer, the unanswered list and both disclosure formats", async () => {
    mockApi(routes());
    renderWithSession(<ValueAndTitles classes={[classPM]} onChanged={() => {}} />);
    const group = await screen.findByRole("group", { name: "Class PM" });
    expect(within(group).getByText(/9.83%/)).toBeInTheDocument();
    expect(within(group).getByText(/10.07%/)).toBeInTheDocument();
    expect(within(group).getAllByText("meets 10%")).toHaveLength(1);
    expect(within(group).getByText(/NOT based on a registered valuer/)).toBeInTheDocument();
    expect(await screen.findByText("1 not answered")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "CARO title deed rows" })).getAllByRole("columnheader")).toHaveLength(6);
    expect(within(screen.getByRole("table", { name: "Schedule III title deed rows" })).getAllByRole("columnheader")).toHaveLength(7);
  });

  it("does not claim 'not registered' when the question was never answered", async () => {
    mockApi({ ...routes(), "GET /api/revaluation-report": { ...reval, classes: [{ ...result, revalued: [{ ...result.revalued[0], registered_valuer: null }] }] } });
    renderWithSession(<ValueAndTitles classes={[classPM]} onChanged={() => {}} />);
    expect(await screen.findByText(/not stated/)).toBeInTheDocument();
    expect(screen.queryByText(/NOT based on a registered valuer/)).toBeNull();
  });

  it("marks a class as immovable property", async () => {
    const m = mockApi({ ...routes(), "PATCH /api/asset-classes/10": classPM });
    renderWithSession(<ValueAndTitles classes={[classPM]} onChanged={() => {}} />);
    const box = await screen.findByLabelText("PM is immovable property");
    await waitFor(() => expect(box).toBeEnabled());
    await userEvent.click(box);
    await waitFor(() => expect(m.lastCall("PATCH", "/api/asset-classes/10")?.body).toEqual({ is_immovable: true }));
  });
});

describe("Title deed answer", () => {
  it("will not save a failing answer until everything its rows need is there", async () => {
    const m = mockApi({ "GET /api/assets/1/title-deeds": [], "POST /api/assets/1/title-deed": {} });
    renderWithSession(<TitleDeedPanel asset={asset()} onChanged={() => {}} />);
    expect(await screen.findByText("Not answered")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Answer" }));
    const save = screen.getByRole("button", { name: "Save answer" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Title deed question"), "no");
    await userEvent.type(screen.getByLabelText("Title holder"), "S. Rao");
    await userEvent.selectOptions(screen.getByLabelText("Related party"), "director");
    await userEvent.type(screen.getByLabelText("Held since"), "2020-04-01");
    await userEvent.type(screen.getByLabelText("Title reason"), "Registration pending");
    expect(save).toBeDisabled(); // the balance sheet line item is still missing
    await userEvent.type(screen.getByLabelText("Balance sheet line item"), "PPE");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/assets/1/title-deed")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets/1/title-deed")?.body).toMatchObject({
      held_in_company_name: false, title_holder: "S. Rao", related_party: "director", held_since: "2020-04-01", is_lessee_property: false });
  });
});

describe("Asset drawer: value changes", () => {
  const routes = (events = [event()]) => ({
    "GET /api/assets/1": asset(), "GET /api/assets/1/events": events, "GET /api/findings": [], "GET /api/asset-classes": [classPM],
    "GET /api/component-status": { entity_id: 1, as_on: "2026-11-26", needs_assessment: 0, not_configured: 0, not_configured_classes: [], rows: [] },
    "GET /api/assets/1/component-assessments": [],
  });

  it("asks whether a registered valuer was used before a revaluation can be recorded", async () => {
    const m = mockApi({ ...routes(), "POST /api/assets/1/events": event() });
    renderWithSession(<AssetDetail assetId={1} onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Record event" }));
    await userEvent.selectOptions(screen.getByLabelText("Event type"), "revalue");
    await userEvent.type(screen.getByLabelText("Event date"), "2026-10-01");
    await userEvent.type(screen.getByLabelText("Event amount"), "1200000");
    const form = screen.getByRole("form", { name: "Record event" });
    const save = within(form).getByRole("button", { name: "Record event" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Registered valuer used"), "no");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/assets/1/events")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/assets/1/events")?.body).toMatchObject({ event_type: "revalue", amount: "1200000", is_registered_valuer: false });
  });

  it("shows the figures after a value change, and no title deed card for a movable asset", async () => {
    mockApi({ ...routes([event(), event({ id: 2, event_type: "impair", occurred_on: "2026-10-01", amount: "5000.00" })]),
      "GET /api/assets/1/book-depreciation": { asset_id: 1, fy_label: "2026-27", bases: [{ basis: "schedule_ii", line: yearLine({ impairment: "5000.00" }) }] } });
    renderWithSession(<AssetDetail assetId={1} onChanged={() => {}} />);
    const table = await screen.findByRole("table", { name: "Value change effects" });
    expect(within(table).getByText("₹5,000.00")).toBeInTheDocument();
    expect(screen.queryByText("Title deed (immovable property)")).toBeNull();
  });
});
