import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ErrorBoundary from "../components/ErrorBoundary";
import { currentFinancialYear, financialYears } from "../session";
import type { Movement, ScheduleIII } from "../types";
import { mockApi, renderWithSession } from "../test/fakeApi";
import OutputsScreen from "./OutputsScreen";
import ScheduleIIINote from "./ScheduleIIINote";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("The list of financial years", () => {
  it("moves on by itself: April starts the next year", () => {
    expect(currentFinancialYear(new Date(2027, 2, 31))).toBe(2026);
    expect(currentFinancialYear(new Date(2027, 3, 1))).toBe(2027);
    expect(financialYears(new Date(2026, 10, 27))).toEqual([2025, 2026]);
    expect(financialYears(new Date(2028, 5, 1))).toEqual([2025, 2026, 2027, 2028]);
  });
});

describe("A screen that fails to draw", () => {
  it("shows a message instead of a blank app, and can be tried again", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    let broken = true;
    const Fragile = () => { if (broken) throw new Error("unexpected figure"); return <p>Back again</p>; };
    render(<><p>The rest of the app</p><ErrorBoundary><Fragile /></ErrorBoundary></>);
    expect(screen.getByText("This screen could not be shown")).toBeInTheDocument();
    expect(screen.getByText("The rest of the app")).toBeInTheDocument();
    broken = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByText("Back again")).toBeInTheDocument();
  });
});

describe("Printing an output", () => {
  it("prints the output with a heading that says which company, year and that it is a draft", async () => {
    mockApi({});
    const print = vi.fn();
    vi.stubGlobal("print", print);
    renderWithSession(<OutputsScreen />);
    await userEvent.click(screen.getByRole("button", { name: "Print or save as PDF" }));
    expect(print).toHaveBeenCalledOnce();
    const heading = await screen.findByTestId("print-heading");
    expect(await within(heading).findByText(/Demo Manufacturing Pvt Ltd/)).toBeInTheDocument();
    expect(heading).toHaveTextContent("Schedule III note, financial year 2026-27");
    expect(heading).toHaveTextContent("Draft from the app's records");
    expect(heading).toHaveClass("print-only");
  });
});

describe("Figures that are not complete", () => {
  const zero: Movement = { assets: 0, gross_opening: "0.00", additions: "0.00", gross_revaluation: "0.00", gross_disposals: "0.00", gross_closing: "0.00",
    accumulated_opening: "0.00", charge: "0.00", impairment: "0.00", accumulated_disposals: "0.00", accumulated_revaluation: "0.00",
    accumulated_closing: "0.00", net_opening: "0.00", net_closing: "0.00" };
  const now: Movement = { ...zero, assets: 1, gross_closing: "500000.00", net_closing: "260000.00" };
  const empty = { fy_start_year: 2026, as_at: "2027-03-31", balance_ppe: "0.00", balance_intangible: "0.00", balance_total: "0.00", projects: [], ageing: [], completion_schedule: [], not_estimated: [] };
  const data: ScheduleIII = {
    entity_id: 1, fy_start_year: 2026, fy_label: "2026-27", previous_fy_label: "2025-26", year_end: "2027-03-31", as_at: "2026-11-27",
    year_has_ended: false, basis: "ind_as", statements_basis: "ind_as", framework: "ind_as", open_points: ["1 asset(s) are left out of the 2025-26 totals."],
    ppe_note: { problems: [], left_out: [{ year: "previous", asset_id: 9, asset_code: "OLD", description: "Boiler", class_code: "PM", recorded_cost: "500000.00", reason: "figures start later" }],
      categories: [{ category: "ppe", total_current: now, total_previous: zero, classes: [{ asset_class_id: 10, class_code: "PM", class_name: "Plant and machinery", current: now, previous: zero }] }] },
    cwip: empty, cwip_previous: empty,
    title_deeds: { as_at: "2026-11-27", immovable_classes: 0, properties: 0, unanswered: [], disputes: [], rows: [] },
  };

  it("never shows a zero for a year whose assets are all left out", async () => {
    mockApi({ "GET /api/schedule-iii": data });
    renderWithSession(<ScheduleIIINote />);
    const previous = await screen.findByRole("table", { name: "Property, plant and equipment gross block 2025-26" });
    expect(within(previous).queryByText("₹0.00")).toBeNull();
    expect(within(previous).getAllByText("Incomplete").length).toBeGreaterThanOrEqual(10);
    // the complete year keeps its figures, zeros included
    const current = screen.getByRole("table", { name: "Property, plant and equipment gross block 2026-27" });
    expect(within(current).queryByText("Incomplete")).toBeNull();
    expect(within(current).getAllByText("₹5,00,000.00")).toHaveLength(2);
    const net = screen.getByRole("table", { name: "Property, plant and equipment net block" });
    expect(within(net).getAllByText("₹2,60,000.00")).toHaveLength(2);
    expect(within(net).queryByText("₹0.00")).toBeNull();
  });
});
