import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { mockFetch } from "../test/helpers";
import { useResource } from "./useResource";

describe("useResource", () => {
  it("keeps the old answer on screen while a new filter loads, and clears it for a different resource", async () => {
    const release: () => void = () => {};
    mockFetch((c) => (c.url.includes("a/") ? (c.url.includes("q=2") ? undefined : { body: { v: "one" } }) : c.url.includes("b/") ? { body: { v: "other" } } : undefined));
    const fetchSpy = vi.mocked(fetch);
    const { result, rerender } = renderHook(({ path, q }) => useResource<{ v: string }>(path, { q }), { initialProps: { path: "a/", q: "1" } });
    await waitFor(() => expect(result.current.data?.v).toBe("one"));
    rerender({ path: "a/", q: "2" });
    expect(result.current.data?.v).toBe("one"); // not blanked
    expect(result.current.loading).toBe(true);
    rerender({ path: "b/", q: "2" });
    expect(result.current.data).toBeNull(); // a different resource must not show the old one
    await waitFor(() => expect(result.current.data?.v).toBe("other"));
    void release; void fetchSpy;
  });
});
