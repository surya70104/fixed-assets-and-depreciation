import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeferredTaxBridge as Bridge, DeferredTaxLine } from "../types";
import { mockApi, reply, renderWithSession } from "../test/fakeApi";
import DeferredTaxBridge from "./DeferredTaxBridge";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const line = (over: Partial<DeferredTaxLine> = {}): DeferredTaxLine => ({
  block_class_code: "PM_GENERAL", classes: [{ class_code: "PM", class_name: "Plant and machinery", book_opening: "0.00", book_closing: "900000.00" }],
  assets: [{ asset_id: 1, asset_code: "PM-001", description: "Lathe", class_code: "PM", book_opening: "0.00", book_closing: "900000.00", note: null }],
  tax: { block_id: 5, rate_pct: "15.0000", opening_wdv: "0.00", additions_full: "1000000.00", additions_half: "0.00", deductions: "0.00",
    depreciation: "150000.00", closing_wdv: "850000.00", additions_by: ["PM-001"], sales_by: [], warnings: [] },
  book_opening: "0.00", book_closing: "900000.00", opening_difference: "0.00", closing_difference: "50000.00", deferred_tax: "12500.00", problems: [], ...over,
});
const rate = (year: number, pct: string) => ({ id: year, fy_start_year: year, rate_pct: pct, reason: "Effective rate per computation" });
const bridge = (over: Partial<Bridge> = {}): Bridge => ({
  entity_id: 1, fy_start_year: 2026, fy_label: "2026-27", previous_fy_label: "2025-26", year_end: "2027-03-31", year_has_ended: false, basis: "ind_as",
  lines: [line()], not_compared: [], not_in_use: [],
  opening: { book: "0.00", tax: "0.00", difference: "0.00", rate_pct: "25.0000", deferred_tax: "0.00", liabilities: "0.00", assets: "0.00" },
  closing: { book: "900000.00", tax: "850000.00", difference: "50000.00", rate_pct: "25.0000", deferred_tax: "12500.00", liabilities: "12500.00", assets: "0.00" },
  movement: { amount: "12500.00", from_difference: "12500.00", from_rate: "0.00" }, rate: rate(2026, "25.0000"), previous_rate: rate(2025, "25.0000"),
  open_points: [], ...over,
});
const nothing = { book: null, tax: null, difference: null, rate_pct: "25.0000", deferred_tax: null, liabilities: null, assets: null };

const open = (routes: Record<string, unknown> = {}) => {
  const m = mockApi({ "GET /api/deferred-tax": bridge(), ...routes });
  renderWithSession(<DeferredTaxBridge />);
  return m;
};

describe("Deferred tax bridge", () => {
  it("shows books, tax, the difference, the tax on it, what it points to and the movement", async () => {
    open();
    const summary = await screen.findByRole("table", { name: "Deferred tax summary" });
    for (const amount of ["₹9,00,000.00", "₹8,50,000.00", "₹50,000.00"]) expect(within(summary).getByText(amount)).toBeInTheDocument();
    expect(within(summary).getByText("Deferred tax liability")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Deferred tax movement" })).getAllByText("₹12,500.00")).toHaveLength(2);
  });

  it("calls a negative figure an asset and shows it without a minus sign", async () => {
    open({ "GET /api/deferred-tax": bridge({ lines: [line({ closing_difference: "-130000.00", deferred_tax: "-32500.00" })] }) });
    const table = await screen.findByRole("table", { name: "Deferred tax by block" });
    expect(within(table).getByText("Deferred tax asset")).toBeInTheDocument();
    expect(within(table).getByText("₹32,500.00")).toBeInTheDocument();
  });

  it("says Incomplete or No rate instead of showing a zero for what is not known", async () => {
    open({ "GET /api/deferred-tax": bridge({ closing: nothing, movement: null, previous_rate: null,
      opening: { book: "260000.00", tax: "200000.00", difference: "60000.00", rate_pct: null, deferred_tax: null, liabilities: null, assets: null },
      lines: [line({ tax: null, closing_difference: null, deferred_tax: null, problems: ["The saved 2026-27 block is out of date."] })] }) });
    const summary = await screen.findByRole("table", { name: "Deferred tax summary" });
    expect(within(summary).getAllByText("Incomplete").length).toBeGreaterThanOrEqual(5);
    expect(within(summary).getAllByText("No rate").length).toBeGreaterThanOrEqual(3);
    expect(within(summary).queryByText("₹0.00")).toBeNull();
    expect(screen.getByText("The totals are incomplete")).toBeInTheDocument();
    expect(screen.getByText("The saved 2026-27 block is out of date.")).toBeInTheDocument();
    expect(screen.getByText("Not usable")).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
  });

  it("adds up the books net block of a class that sits in two tax blocks", async () => {
    open({ "GET /api/deferred-tax": bridge({ lines: [line(), line({ block_class_code: "FURNITURE",
      classes: [{ class_code: "PM", class_name: "Plant and machinery", book_opening: "0.00", book_closing: "100000.50" }] })] }) });
    const table = await screen.findByRole("table", { name: "Books net block by class" });
    expect(within(table).getByText("₹10,00,000.50")).toBeInTheDocument();
    expect(within(table).getByText("PM_GENERAL, FURNITURE")).toBeInTheDocument();
  });

  it("opens a block to show the assets behind it", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Details of PM_GENERAL" }));
    expect(within(screen.getByRole("table", { name: "PM_GENERAL assets" })).getByText("PM-001")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "PM_GENERAL tax block" })).getByText("₹1,50,000.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Details of PM_GENERAL" }));
    expect(screen.queryByRole("table", { name: "PM_GENERAL assets" })).toBeNull();
  });

  it("lists what is outside the totals", async () => {
    open({ "GET /api/deferred-tax": bridge({ not_compared: [{ asset_id: 7, asset_code: "LEASE", description: "Office", class_code: "ROU",
      book_value: "240000.00", reason: "a right-of-use asset has no tax block" }] }) });
    const table = await screen.findByRole("table", { name: "Assets with no tax block" });
    expect(within(table).getByText("a right-of-use asset has no tax block")).toBeInTheDocument();
  });

  it("will not save a rate without a sensible figure and its source", async () => {
    const m = open({ "POST /api/deferred-tax-rates": {} });
    await userEvent.click(await screen.findByRole("button", { name: "Record a rate" }));
    const save = screen.getByRole("button", { name: "Save rate" });
    await userEvent.type(screen.getByLabelText("Rate percent"), "125");
    await userEvent.type(screen.getByLabelText("Rate reason"), "Per the tax computation");
    expect(save).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Rate percent"));
    await userEvent.type(screen.getByLabelText("Rate percent"), "25.168");
    await userEvent.selectOptions(screen.getByLabelText("Rate year"), "2025");
    await userEvent.click(save);
    await waitFor(() => expect(m.callsTo("POST", "/api/deferred-tax-rates")).toHaveLength(1));
    expect(m.lastCall("POST", "/api/deferred-tax-rates")?.body).toEqual({ entity_id: 1, fy_start_year: 2025, rate_pct: "25.168", reason: "Per the tax computation" });
  });

  it("gives a viewer no way to set a rate", async () => {
    localStorage.setItem("oak.userId", "3");
    open();
    await screen.findByRole("table", { name: "Deferred tax summary" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Record a rate" })).toBeNull());
  });

  it("shows the server's message when the bridge cannot be prepared", async () => {
    open({ "GET /api/deferred-tax": () => reply(422, { detail: "The tax year runs April to March" }) });
    expect(await screen.findByText("The tax year runs April to March")).toBeInTheDocument();
  });
});
