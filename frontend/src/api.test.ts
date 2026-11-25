import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, describeError, setUserId } from "./api";
import { mockApi, reply } from "./test/fakeApi";

afterEach(() => { vi.unstubAllGlobals(); setUserId(1); });

describe("describeError", () => {
  it("passes a text detail through", () => expect(describeError({ detail: "Nope" }, 400)).toBe("Nope"));
  it("turns a validation list into one sentence", () => {
    expect(describeError({ detail: [{ loc: ["body", "cost"], msg: "bad" }, { loc: ["query", "x", 0], msg: "worse" }] }, 422)).toBe("cost: bad; x.0: worse");
  });
  it("falls back to the status", () => expect(describeError(null, 500)).toBe("The server answered 500"));
});

describe("api", () => {
  it("sends the chosen user as X-User-Id", async () => {
    const m = mockApi();
    setUserId(3);
    await api.me();
    expect(m.lastCall("GET", "/api/me")?.headers["X-User-Id"]).toBe("3");
  });
  it("builds the query string and skips empty values", async () => {
    const m = mockApi({ "GET /api/findings": [] });
    await api.findings(4, { status: "open", finding_type: "" });
    const q = m.lastCall("GET", "/api/findings")!.query;
    expect(q.get("entity_id")).toBe("4");
    expect(q.get("status")).toBe("open");
    expect(q.has("finding_type")).toBe(false);
  });
  it("returns nothing for 204", async () => {
    mockApi({ "DELETE /api/ledger-mappings/9": reply(204, null) });
    await expect(api.deleteMapping(9)).resolves.toBeUndefined();
  });
  it("throws ApiError with the server's sentence", async () => {
    mockApi({ "GET /api/spine/trial-balance": reply(409, { detail: "Trial Balance is not locked" }) });
    await expect(api.trialBalance(1, 2026)).rejects.toMatchObject({ status: 409, message: "Trial Balance is not locked" });
  });
  it("explains a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("fail"); }));
    const err = await api.me().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(0);
  });
});
