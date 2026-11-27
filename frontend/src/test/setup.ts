import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
  try {
    localStorage.clear();
  } catch {
    /* some environments block storage */
  }
});

// The test data is written for financial year 2026-27, so the tests' calendar stays inside it. Timers stay real.
vi.useFakeTimers({ toFake: ["Date"] });
vi.setSystemTime(new Date(2026, 10, 27, 12, 0, 0));

