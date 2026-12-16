import { useState } from "react";
import { ChevronDown, FileUp } from "lucide-react";
import Papa from "papaparse";
import { validDate } from "../../../lib/format";
import { yahooTicker } from "../../../lib/ticker";
import type { Price } from "../simulate";
import "./PriceImport.css";

const maxRows = 35_000;
const mb = 1024 * 1024;
const ticker = /^[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]{1,3})?$/;

function readText(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read this file."));
    reader.readAsText(file);
  });
}

function pricesFrom(text: string): Price[] {
  const {data, errors} = Papa.parse<string[]>(text, {
    delimiter: ",", skipEmptyLines: "greedy", preview: maxRows + 2,
  });
  if (errors.length) throw new Error("Check the CSV formatting and quotation marks.");
  const fields = (data.shift() ?? []).map(field => field.trim().toLowerCase().replace(/\s+/g, " "));
  const dateIndex = fields.indexOf("date");
  const adjusted = (field: string) => field === "adj close" || field === "adjusted close";
  const priceIndex = fields.findIndex(adjusted);
  if (dateIndex < 0 || dateIndex !== fields.lastIndexOf("date") || fields.filter(adjusted).length !== 1) {
    throw new Error("Include one Date column and one Adj Close or Adjusted Close column.");
  }
  if (data.length < 2 || data.length > maxRows) throw new Error("Include 2 to 35,000 daily prices.");
  const dates = new Set<string>();
  const prices = data.map((row, index) => {
    const line = index + 2;
    if (row.length !== fields.length) throw new Error("Check the columns in row " + line + ".");
    const date = row[dateIndex].trim();
    if (!validDate(date)) throw new Error("Use a valid YYYY-MM-DD date in row " + line + ".");
    if (dates.has(date)) throw new Error("Remove the duplicate date " + date + ".");
    dates.add(date);
    const raw = row[priceIndex].trim();
    const value = Number(raw);
    if (!/^(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(raw) || !Number.isFinite(value) || value <= 0) {
      throw new Error("Use a positive adjusted close in row " + line + ".");
    }
    return {date, value};
  });
  return prices.sort((a, b) => a.date < b.date ? -1 : 1);
}

type Props = {onImport: (histories: Map<string, Price[]>) => void; reserved: string[]};

export default function PriceImport({onImport, reserved}: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function load(files: File[]) {
    if (!files.length) return;
    setError("");
    setMessage("");
    setBusy(true);
    const histories = new Map<string, Price[]>();
    const blocked = new Set(reserved.map(yahooTicker));
    let name = "";
    try {
      if (files.length > 30 || files.reduce((bytes, file) => bytes + file.size, 0) > 20 * mb) {
        throw new Error("Choose up to 30 CSV files totaling 20 MB or less.");
      }
      for (const file of files) {
        name = file.name;
        const symbol = yahooTicker(name.slice(0, -4));
        if (!/\.csv$/i.test(name) || !ticker.test(symbol)) throw new Error("Name the file after a ticker, like NVDA.csv.");
        if (blocked.has(symbol)) throw new Error(symbol + " is reserved for a TSP fund.");
        if (histories.has(symbol)) throw new Error("Choose just one file for " + symbol + ".");
        if (file.size > 5 * mb) throw new Error("Keep each file under 5 MB.");
        histories.set(symbol, pricesFrom(await readText(file)));
      }
      name = "";
      onImport(histories);
      setMessage("Imported " + [...histories.keys()].join(", ") + ". Select the ticker in a holding dropdown.");
    } catch (reason) {
      setError((name ? name + " — " : "") + (reason instanceof Error ? reason.message : "Could not import prices."));
    } finally {
      setBusy(false);
    }
  }

  return <section className="bt-price-import">
    <details>
      <summary><FileUp size={15}/>Import price history<ChevronDown size={14}/></summary>
      <p>Use one CSV per ticker, like <b>NVDA.csv</b>. Include <b>Date</b> (YYYY-MM-DD) and <b>Adj Close</b> or <b>Adjusted Close</b>.</p>
      <p>Files stay in this browser tab. Imported prices replace matching archive prices for this session.</p>
      <label className="bt-file-picker">
        {busy ? "Reading files…" : "Choose CSV files"}
        <input type="file" accept=".csv,text/csv" multiple disabled={busy} onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = "";
          void load(files);
        }}/>
      </label>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </details>
  </section>;
}
