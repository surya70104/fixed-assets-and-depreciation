import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";
import { SessionProvider } from "../session";
import { entity } from "./fixtures";

export interface Call {
  method: string;
  path: string;
  query: URLSearchParams;
  headers: Record<string, string>;
  body: Record<string, unknown> | undefined;
}

type Handler = (call: Call) => unknown;

export const reply = (status: number, body: unknown) =>
  new Response(body === null ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const ROLES: Record<string, { id: number; role: string; name: string }> = {
  "1": { id: 1, role: "preparer", name: "Demo Preparer" },
  "2": { id: 2, role: "reviewer", name: "Demo Reviewer" },
  "3": { id: 3, role: "read_only", name: "Demo Viewer (read only)" },
};

/** Replace fetch with an in-memory backend. Routes are keyed "METHOD /path"; a handler returns the JSON body (or a Response). */
export function mockApi(routes: Record<string, Handler | unknown> = {}) {
  const calls: Call[] = [];
  const table: Record<string, Handler | unknown> = {
    "GET /api/me": (c: Call) => {
      const u = ROLES[c.headers["X-User-Id"]] ?? ROLES["1"];
      return { id: u.id, email: `${u.role}@demo.test`, name: u.name, role: u.role };
    },
    "GET /api/entities": [entity],
    ...routes,
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    const call: Call = {
      method, path: url.pathname, query: url.searchParams, headers: (init?.headers ?? {}) as Record<string, string>,
      body: init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined,
    };
    calls.push(call);
    const entry = table[`${method} ${url.pathname}`];
    if (entry === undefined) return reply(404, { detail: `No mock for ${method} ${url.pathname}` });
    const result = typeof entry === "function" ? await (entry as Handler)(call) : entry;
    return result instanceof Response ? result : reply(200, result);
  });
  vi.stubGlobal("fetch", fetchMock);
  return {
    calls,
    callsTo: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path),
    lastCall: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path).at(-1),
  };
}

/** Render a screen inside the session (role / entity / financial year), as the real app does. */
export function renderWithSession(ui: ReactElement) {
  return render(<SessionProvider>{ui}</SessionProvider>);
}
