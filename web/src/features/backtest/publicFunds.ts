import archive from "./archive.json";

export const hosted = import.meta.env.VITE_HOSTED_RESEARCH === "1";
export const funds = new Map([
  ["TSP-C", "C · U.S. large cap"], ["TSP-S", "S · U.S. small & mid cap"],
  ["TSP-I", "I · International"], ["TSP-F", "F · Bonds"], ["TSP-G", "G · Government"],
  ["TSP-LIN", "L Income"],
  ...Array.from({length: 10}, (_, i) => {
    const year = 2030 + i * 5;
    return ["TSP" + year, "L " + year] as const;
  }),
]);
export const archiveSymbols = new Set<string>(archive);
