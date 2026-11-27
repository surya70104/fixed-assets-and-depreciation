import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { assets, bookRows, classPM, classSW } from "./test/fixtures";
import { mockApi } from "./test/fakeApi";

const routes = {
  "GET /api/asset-classes": [classPM, classSW],
  "GET /api/assets": assets,
  "GET /api/book-depreciation": { fy_label: "2026-27", assets_with_errors: 0, rows: bookRows.slice(0, 3) },
};

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("App frame", () => {
  it("shows six tabs, none of them a placeholder", async () => {
    mockApi(routes);
    render(<App />);
    const tabs = within(await screen.findByRole("navigation", { name: "Screens" })).getAllByRole("button");
    expect(tabs).toHaveLength(6);
    expect(tabs.filter((t) => /pass 2/i.test(t.textContent ?? ""))).toHaveLength(0);
  });

  it("opens each of the three outputs", async () => {
    const m = mockApi(routes);
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: /Outputs/ }));
    await waitFor(() => expect(m.callsTo("GET", "/api/schedule-iii").length).toBeGreaterThan(0));
    await userEvent.click(screen.getByRole("button", { name: "CARO 3(i) pack" }));
    await waitFor(() => expect(m.callsTo("GET", "/api/caro-pack").length).toBeGreaterThan(0));
    await userEvent.click(screen.getByRole("button", { name: "Deferred tax bridge" }));
    await waitFor(() => expect(m.callsTo("GET", "/api/deferred-tax").length).toBeGreaterThan(0));
  });

  it("sends the chosen role and disables writing for the viewer", async () => {
    const m = mockApi(routes);
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: "+ Asset class" })).toBeEnabled());
    await userEvent.selectOptions(screen.getByLabelText("Role"), "3");
    await waitFor(() => expect(m.calls.some((c) => c.headers["X-User-Id"] === "3")).toBe(true));
    expect(await screen.findByText(/signed in as a viewer/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Asset class" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "+ Register asset" })).toBeDisabled();
  });

  it("asks for the other financial year", async () => {
    const m = mockApi(routes);
    render(<App />);
    await screen.findByRole("table", { name: "Asset register" });
    await userEvent.selectOptions(screen.getByLabelText("Financial year"), "2025");
    await waitFor(() => expect(m.lastCall("GET", "/api/book-depreciation")?.query.get("fy_start_year")).toBe("2025"));
  });
});
