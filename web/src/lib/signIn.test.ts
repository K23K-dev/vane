import { afterEach, expect, it, vi } from "vitest";

const origin = "https://disclosed.example";

function page(path: string) {
  const url = new URL(path, origin);
  const replace = vi.fn();
  vi.stubGlobal("window", { location: { href: url.href, origin, pathname: url.pathname, search: url.search, hash: url.hash, replace } });
  return replace;
}

function challenge(status = 401, header = "required", responseUrl?: string) {
  vi.stubGlobal("fetch", vi.fn(async () => {
    const response = new Response("{}", { status, headers: { "X-Disclosed-Login": header } });
    if (responseUrl) Object.defineProperty(response, "url", { value: responseUrl });
    return response;
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

it.each(["market", "chain", "import"])("handles hosted sign-in through the %s request", async kind => {
  const replace = page("/?view=puts&next=https://other.example/");
  challenge();
  const { getMarket } = await import("./market");
  const { loadPuts, importPuts } = await import("./puts");
  const signal = new AbortController().signal;
  const request = kind === "market" ? getMarket(signal) : kind === "chain" ? loadPuts("", signal) :
    importPuts(new File(["fixture"], "private.csv"), signal);
  await expect(request).rejects.toThrow();
  expect(replace).toHaveBeenCalledExactlyOnceWith("/api/sign-in?view=puts");
});

it.each([
  ["/", "market"], ["/?view=discover", "discover"], ["/?view=earnings", "earnings"],
  ["/#earnings", "earnings"], ["/?view=//elsewhere.example/path", "market"],
])("keeps an allowlisted view and coalesces concurrent challenges at %s", async (path, view) => {
  const replace = page(path);
  challenge();
  const { requestApi } = await import("./api");
  await Promise.all([requestApi("/api/market", {}), requestApi("/api/calendar", {})]);
  expect(replace).toHaveBeenCalledExactlyOnceWith(`/api/sign-in?view=${view}`);
});

it.each([
  ["/", "", 401, "", ""],
  ["/", "", 403, "required", ""],
  ["/", "", 503, "required", ""],
  ["/api/sign-in/", "", 401, "required", ""],
  ["/", "https://remote.example", 401, "required", ""],
  ["/", "", 401, "required", "https://remote.example/api/market"],
] as const)("leaves unrelated responses and the sign-in route alone (%s %s %s %s %s)", async (path, base, status, header, responseUrl) => {
  const replace = page(path);
  vi.stubEnv("VITE_API_BASE_URL", base);
  challenge(status, header, responseUrl);
  const { requestApi } = await import("./api");
  expect((await requestApi("/api/market", {})).status).toBe(status);
  expect(replace).not.toHaveBeenCalled();
});
