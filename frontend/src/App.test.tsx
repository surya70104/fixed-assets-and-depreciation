import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { assets, bookRows, classPM, classSW } from "./test/fixtures";
import { mockApi, reply } from "./test/fakeApi";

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

  it("opens ready to work: no role to choose or read, and an old saved viewer choice is ignored", async () => {
    localStorage.setItem("oak.userId", "3"); // left behind by the earlier Role dropdown
    const m = mockApi(routes);
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: "+ Register asset" })).toBeEnabled());
    expect(screen.getByRole("button", { name: "+ Asset class" })).toBeEnabled();
    expect(screen.queryByLabelText("Role")).toBeNull();
    expect(m.calls.every((c) => c.headers["X-User-Id"] === "1")).toBe(true);
  });

  it("shows no role label or viewer message on any of the six screens", async () => {
    const m = mockApi(routes);
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Screens" });
    const asked: Record<string, string> = { Register: "/api/assets", Blocks: "/api/blocks", Reconciliation: "/api/spine/trial-balance",
      Verification: "/api/verification/programmes", CWIP: "/api/cwip", Outputs: "/api/schedule-iii" };
    for (const [name, path] of Object.entries(asked)) {
      await userEvent.click(within(nav).getByRole("button", { name: new RegExp(name) }));
      await waitFor(() => expect(m.callsTo("GET", path).length).toBeGreaterThan(0));
      expect(document.body.textContent).not.toMatch(/viewer|preparer|reviewer|read.only|signed in|signing in|your role/i);
    }
    expect(m.calls.every((c) => c.headers["X-User-Id"] === "1")).toBe(true);
  });

  it("with no company, no screen waits for ever or mentions demo commands", async () => {
    const m = mockApi({ ...routes, "GET /api/entities": [] });
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Screens" });
    await waitFor(() => expect(m.callsTo("GET", "/api/entities").length).toBeGreaterThan(0));
    for (const name of ["Register", "Blocks", "Reconciliation", "Verification", "CWIP", "Outputs"]) {
      await userEvent.click(within(nav).getByRole("button", { name: new RegExp(name) }));
      if (name === "Register" || name === "CWIP") expect(await screen.findByText("No company yet")).toBeInTheDocument();
      expect(document.body.textContent).not.toMatch(/demo|seed command|fixture/i);
    }
    await userEvent.click(within(nav).getByRole("button", { name: /CWIP/ }));
    expect(screen.queryByText(/Loading work in progress/)).toBeNull();
  });

  it("says so when the companies cannot be loaded, instead of looking empty", async () => {
    mockApi({ ...routes, "GET /api/entities": () => reply(401, { detail: "Unknown or inactive user" }) });
    render(<App />);
    expect(await screen.findByText("Could not load your companies")).toBeInTheDocument();
    expect(screen.getByText("Unknown or inactive user")).toBeInTheDocument();
  });

  it("asks for the other financial year", async () => {
    const m = mockApi(routes);
    render(<App />);
    await screen.findByRole("table", { name: "Asset register" });
    await userEvent.selectOptions(screen.getByLabelText("Financial year"), "2025");
    await waitFor(() => expect(m.lastCall("GET", "/api/book-depreciation")?.query.get("fy_start_year")).toBe("2025"));
  });
});
