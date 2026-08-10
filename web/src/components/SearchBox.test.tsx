import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { searchTickers, type SearchResult } from "../lib/api";
import SearchBox from "./SearchBox";

vi.mock("../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../lib/api")>("../lib/api");
  return { ...actual, searchTickers: vi.fn() };
});

const mockedSearch = vi.mocked(searchTickers);
const apple: SearchResult = { ticker: "AAPL", companyName: "Apple Inc.", cik: "0000320193" };
const microsoft: SearchResult = { ticker: "MSFT", companyName: "Microsoft Corp.", cik: "0000789019" };

describe("SearchBox", () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("submits the new query instead of a suggestion from the previous query", async () => {
    mockedSearch.mockResolvedValue([apple]);
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<SearchBox onSelect={onSelect} />);

    const input = screen.getByRole("combobox", { name: "Search ticker or company" });
    await user.type(input, "aap");
    expect(await screen.findByRole("option", { name: /AAPL.*Apple Inc/i })).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "msft");
    await user.click(screen.getByRole("button", { name: "Open" }));

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenCalledWith("MSFT");
  });

  it("ignores an obsolete search failure after a newer query succeeds", async () => {
    let rejectApple!: (reason: Error) => void;
    const appleRequest = new Promise<SearchResult[]>((_, reject) => {
      rejectApple = reject;
    });
    mockedSearch.mockImplementation((query) => (
      query === "a" ? appleRequest : Promise.resolve([microsoft])
    ));
    const user = userEvent.setup();
    render(<SearchBox onSelect={vi.fn()} />);

    const input = screen.getByRole("combobox", { name: "Search ticker or company" });
    await user.type(input, "a");
    await waitFor(() => expect(mockedSearch).toHaveBeenCalledWith("a", expect.any(AbortSignal)));

    await user.clear(input);
    await user.type(input, "m");
    expect(await screen.findByRole("option", { name: /MSFT.*Microsoft Corp/i })).toBeInTheDocument();

    rejectApple(new Error("obsolete provider failure"));
    await waitFor(() => {
      expect(screen.queryByText("obsolete provider failure")).not.toBeInTheDocument();
      expect(screen.getByRole("option", { name: /MSFT.*Microsoft Corp/i })).toBeInTheDocument();
    });
  });
});
