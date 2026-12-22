export type Bar = {
  date: string;
  startDate?: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number | null;
  short_session?: boolean;
};

export type DailyChart = {
  ticker: string;
  company_name: string;
  prices: Bar[];
  completed_session: string;
  previous_session?: string;
  next_session?: string;
  refresh_at: string;
};

export type ScannedChart = DailyChart & {
  scans: {Daily: {patterns: Pattern[]}; Weekly: {bars: Bar[]; patterns: Pattern[]}};
};
export type Interval = keyof ScannedChart["scans"];

// Indexes refer to candles in the selected interval, inclusive.
export type Segment = { start: number; end: number; from: number; to: number };

export type Trend = Segment & {
  side: "Support" | "Resistance";
  anchors: number[];
};

export type Swing = { index: number; side: "high" | "low"; price: number };

export type Quality = {
  grade: "Strong" | "Mixed" | "Weak" | "Early";
  fit: "Clear" | "Ambiguous";
  relativeVolume?: number;
  contraction?: number;
  strength?: number;
  aligned?: boolean;
  followUp?: { label: "Retest held" | "Failed break" | "Held 5 days" | "Pending"; index?: number };
};

type Setup = {
  start: number;
  pivot: number;
  end: number;
  status: "Early" | "Forming" | "Breakout" | "Failed";
  trigger: number;
  invalidation: number;
  detail: string;
  quality?: Quality;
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
  railFit: Quality["fit"];
  railTouches: [number, number];
};

export type Pattern = Reversal | Contraction
  | (Setup & { kind: "Cup and handle" })
  | (Setup & { kind: "Bull flag" | "Bear flag"; rails: [Segment, Segment] });
