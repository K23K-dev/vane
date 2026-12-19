export type Bar = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type DailyChart = {
  ticker: string;
  company_name: string;
  prices: Bar[];
  completed_session: string;
  refresh_at: string;
};

// Indexes refer to trading sessions in the original daily series, inclusive.
export type Segment = { start: number; end: number; from: number; to: number };

export type Trend = Segment & {
  side: "Support" | "Resistance";
  touches: number;
  anchors: number[];
};

export type Swing = { index: number; side: "high" | "low"; price: number };

type Setup = {
  start: number;
  pivot: number;
  end: number;
  status: "Early" | "Forming" | "Breakout" | "Failed";
  trigger: number;
  invalidation: number;
  detail: string;
};

export type Reversal = Setup & {
  kind: "Double top" | "Double bottom" | "Head and shoulders" | "Inverse head and shoulders";
  neckline: Segment;
  turns: number[];
};

export type Contraction = Setup & {
  kind: "Rising wedge" | "Falling wedge" | "Ascending triangle" | "Descending triangle" | "Symmetrical triangle";
  rails: [Segment, Segment];
  breakSide?: "up" | "down";
};

export type Pattern = Reversal | Contraction
  | (Setup & { kind: "Cup and handle" })
  | (Setup & { kind: "Bull flag" | "Bear flag"; rails: [Segment, Segment] });
