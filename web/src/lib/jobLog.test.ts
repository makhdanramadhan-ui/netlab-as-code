import { describe, expect, it } from "vitest";
import { applyJobWsEvent, createInitialJobLogState, isJobActive } from "./jobLog";

describe("jobLog", () => {
  it("transitions from queued to running on line events and settles on status event", () => {
    let state = createInitialJobLogState("queued");
    expect(isJobActive(state.status)).toBe(true);

    state = applyJobWsEvent(state, { type: "line", line: "tests/test_routing.py PASSED" });
    expect(state.status).toBe("running");
    expect(state.lines).toEqual(["tests/test_routing.py PASSED"]);
    expect(isJobActive(state.status)).toBe(true);

    state = applyJobWsEvent(state, {
      type: "status",
      status: "succeeded",
      exit_code: 0,
      error: null,
    });
    expect(state.status).toBe("succeeded");
    expect(state.exitCode).toBe(0);
    expect(state.error).toBeNull();
    expect(isJobActive(state.status)).toBe(false);
  });

  it("records error message on failed status event", () => {
    let state = createInitialJobLogState("running");
    state = applyJobWsEvent(state, {
      type: "status",
      status: "failed",
      exit_code: 1,
      error: "Command exited with status 1",
    });
    expect(state.status).toBe("failed");
    expect(state.exitCode).toBe(1);
    expect(state.error).toBe("Command exited with status 1");
    expect(isJobActive(state.status)).toBe(false);
  });
});
