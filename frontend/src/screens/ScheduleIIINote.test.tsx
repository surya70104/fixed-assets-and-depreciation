import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CwipReport, Movement, ScheduleIII } from "../types";
import { mockApi, reply, renderWithSession } from "../test/fakeApi";
import ScheduleIIINote from "./ScheduleIIINote";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const movement = (over: Partial<Movement> = {}): Movement => ({
  assets: 1, gross_opening: "0.00", additions: "0.00", gross_revaluation: "0.00", gross_disposals: "0.00", gross_closing: "0.00",
  accumulated_opening: "0.00", charge: "0.00", impairment: "0.00", accumulated_disposals: "0.00", accumulated_revaluation: "0.00",
  accumulated_closing: "0.00", net_opening: "0.00", net_closing: "0.00", ...over,
});
const now = movement({ gross_opening: "1000000.00", additions: "500000.00", gross_closing: "1500000.00", accumulated_opening: "100000.00",
  charge: "200000.00", accumulated_closing: "300000.00", net_opening: "900000.00", net_closing: "1200000.00" });
const before = movement({ additions: "1000000.00", gross_closing: "1000000.00", charge: "100000.00", accumulated_closing: "100000.00", net_closing: "900000.00" });

const noCwip = (fy: number): CwipReport => ({ fy_start_year: fy, as_at: `${fy + 1}-03-31`, balance_ppe: "0.00", balance_intangible: "0.00",
  balance_total: "0.00", projects: [], ageing: [], completion_schedule: [], not_estimated: [] });
const buckets = (under: string) => ({ under_1: under, years_1_2: "0.00", years_2_3: "0.00", over_3: "0.00", total: under });
const withCwip = (fy: number, amount: string): CwipReport => ({ ...noCwip(fy), projects: [{ id: 1 } as CwipReport["projects"][number]],
  ageing: (["spend_date", "project_start"] as const).map((basis) => ({ kind: "ppe" as const, basis,
    rows: [{ status: "total" as const, amounts: buckets(basis === "spend_date" ? amount : "1.00") }] })) });

const note = (over: Partial<ScheduleIII> = {}): ScheduleIII => ({
  entity_id: 1, fy_start_year: 2026, fy_label: "2026-27", previous_fy_label: "2025-26", year_end: "2027-03-31", as_at: "2026-11-27",
  year_has_ended: false, basis: "ind_as", statements_basis: "ind_as", framework: "ind_as", open_points: ["1 asset(s) are left out of the 2026-27 totals."],
  ppe_note: { problems: [], left_out: [{ year: "current", asset_id: 9, asset_code: "NO-BASIS", description: "Pump", class_code: "PM",
    recorded_cost: "20000.00", reason: "it has no Ind AS 16 basis" }],
    categories: [{ category: "ppe", total_current: now, total_previous: before,
      classes: [{ asset_class_id: 10, class_code: "PM", class_name: "Plant and machinery", current: now, previous: before }] }] },
  cwip: noCwip(2026), cwip_previous: noCwip(2025),
  title_deeds: { as_at: "2026-11-27", immovable_classes: 1, properties: 1, unanswered: [], disputes: ["BLD-1: Suit filed by a former owner"],
    rows: [{ asset_code: "BLD-1", bs_line_item: "Property, plant and equipment", description: "Factory building", gross_carrying_value: "5000000.00",
      held_in_name_of: "S. Rao", related_party: "Yes - director", held_since: "2020-04-01", reason: "Registration pending" }] },
  ...over,
});

const open = (routes: Record<string, unknown> = {}) => {
  const m = mockApi({ "GET /api/schedule-iii": note(), ...routes });
  renderWithSession(<ScheduleIIINote />);
  return m;
};

describe("Schedule III note", () => {
  it("shows gross block, accumulated depreciation and net block by class with the comparative", async () => {
    open();
    const gross = await screen.findByRole("table", { name: "Property, plant and equipment gross block 2026-27" });
    expect(within(gross).getByText("Plant and machinery")).toBeInTheDocument();
    expect(within(gross).getAllByText("₹15,00,000.00")).toHaveLength(2); // the class and the total
    expect(screen.getByRole("table", { name: "Property, plant and equipment gross block 2025-26" })).toBeInTheDocument();
    const net = screen.getByRole("table", { name: "Property, plant and equipment net block" });
    expect(within(net).getAllByText("₹12,00,000.00")).toHaveLength(2);
    expect(within(net).getAllByText("₹9,00,000.00")).toHaveLength(2);
  });

  it("puts what is left out and what is open in front of the figures", async () => {
    open();
    const left = await screen.findByRole("table", { name: "Assets left out" });
    expect(within(left).getByText("it has no Ind AS 16 basis")).toBeInTheDocument();
    expect(screen.getByText("The totals below are incomplete")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Open points" })).getAllByRole("listitem")).toHaveLength(1);
  });

  it("shows the title deed rows in the Schedule III format, with disputes", async () => {
    open();
    const deeds = await screen.findByRole("table", { name: "Schedule III title deed table" });
    expect(within(deeds).getByText("Relevant balance sheet line item")).toBeInTheDocument();
    expect(within(deeds).getByText("1 Apr 2020")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Titles in dispute" })).toHaveTextContent("former owner");
  });

  it("ages CWIP for both years, and one switch changes both", async () => {
    open({ "GET /api/schedule-iii": note({ cwip: withCwip(2026, "60000.00"), cwip_previous: withCwip(2025, "40000.00") }) });
    const current = await screen.findByRole("table", { name: "Ageing: Capital work in progress" });
    expect(within(current).getAllByText("₹60,000.00").length).toBeGreaterThan(0);
    const comparative = screen.getByRole("table", { name: "Comparative ageing: Capital work in progress" });
    expect(within(comparative).getAllByText("₹40,000.00").length).toBeGreaterThan(0);
    expect(screen.getAllByLabelText("Ageing basis")).toHaveLength(1);
    await userEvent.selectOptions(screen.getByLabelText("Ageing basis"), "project_start");
    expect(within(screen.getByRole("table", { name: "Comparative ageing: Capital work in progress" })).getAllByText("₹1.00").length).toBeGreaterThan(0);
  });

  it("says when no project is recorded", async () => {
    open();
    expect(await screen.findByText("No project is recorded for either year.")).toBeInTheDocument();
  });

  it("asks for the other basis when chosen", async () => {
    const m = open({ "GET /api/schedule-iii": (c: { query: URLSearchParams }) => note({ basis: c.query.get("basis") === "schedule_ii" ? "schedule_ii" : "ind_as" }) });
    await userEvent.click(await screen.findByRole("button", { name: "Schedule II" }));
    await waitFor(() => expect(m.lastCall("GET", "/api/schedule-iii")?.query.get("basis")).toBe("schedule_ii"));
    expect(await screen.findByRole("button", { name: "Schedule II", pressed: true })).toBeInTheDocument();
  });

  it("shows the server's message when the note cannot be prepared", async () => {
    open({ "GET /api/schedule-iii": () => reply(422, { detail: "That financial year has not started" }) });
    expect(await screen.findByText("That financial year has not started")).toBeInTheDocument();
  });
});
