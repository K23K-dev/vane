import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import PriceImport from "../../features/backtest/components/PriceImport";

const csv = "Date,Adj Close\n2024-02-28,102.25\n2024-02-29,103";
const file = (name: string, content = csv) => new File([content], name, {type: "text/csv"});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function setup() {
  const onImport = vi.fn();
  render(<PriceImport reserved={["TSP-C", "TSP-LIN", "TSP2075"]} onImport={onImport}/>);
  fireEvent.click(screen.getByText("Import price history"));
  const input = screen.getByLabelText("Choose CSV files");
  return {onImport, choose: (...files: File[]) => fireEvent.change(input, {target: {files}})};
}

it("imports multiple files locally, normalizes tickers and sorts adjusted closes", async () => {
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  const {onImport, choose} = setup();
  choose(file("nvda.csv"), file("brk.b.CSV", '\ufeff"Adjusted Close",Close,DATE,Volume\r\n' +
    '"103",120,2024-02-29,"1,234"\r\n102.25,119,2024-02-28,1234\r\n'));
  expect(await screen.findByRole("status")).toHaveTextContent(/NVDA, BRK-B.*holding dropdown/);
  const expected = [{date: "2024-02-28", value: 102.25}, {date: "2024-02-29", value: 103}];
  expect(onImport).toHaveBeenCalledWith(new Map([["NVDA", expected], ["BRK-B", expected]]));
  expect(request).not.toHaveBeenCalled();
});

it.each([
  [file("tsp.c.csv"), /reserved/],
  [file("tsp2075.csv"), /reserved/],
  [file("not a ticker.csv"), /Name the file/],
  [file("ABC.csv", csv.replace("Adj Close", "Close")), /Adjusted Close/],
  [file("ABC.csv", csv.replace("2024-02-29", "2023-02-29")), /YYYY-MM-DD/],
  [file("ABC.csv", csv.replace("2024-02-29", "2024-2-29")), /YYYY-MM-DD/],
  [file("ABC.csv", csv.replace("2024-02-29", "2024-02-28")), /duplicate date/],
  [file("ABC.csv", csv.replace("103", "0")), /positive/],
  [file("ABC.csv", csv.replace("103", "-1")), /positive/],
  [file("ABC.csv", csv.replace("103", "1e999")), /positive/],
  [file("ABC.csv", csv.replace("103", "NaN")), /positive/],
  [file("ABC.csv", csv + "\n2024-03-01,103".repeat(35_000)), /35,000/],
  [file("ABC.csv", "x".repeat(5 * 1024 * 1024 + 1)), /5 MB/],
])("rejects invalid files before calling the parent with a partial batch (#%#)", async (bad, message) => {
  const {onImport, choose} = setup();
  choose(file("NVDA.csv"), bad);
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(onImport).not.toHaveBeenCalled();
});

it("rejects duplicate symbols and allows a corrected selection", async () => {
  const {onImport, choose} = setup();
  choose(file("BRK.B.csv"), file("brk-b.csv"));
  expect(await screen.findByRole("alert")).toHaveTextContent("one file for BRK-B");
  expect(onImport).not.toHaveBeenCalled();
  choose(file("BRK.B.csv"));
  expect(await screen.findByRole("status")).toHaveTextContent("Imported BRK-B");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(onImport).toHaveBeenCalledOnce();
});
