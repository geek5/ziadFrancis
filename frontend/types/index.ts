/**
 * Typed API contracts shared with the Python backend (see
 * backend/api/schemas.py and backend/core/visuals.py).
 */
export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface VisualStyle {
  fillColor?: string;
  borderColor?: string;
  borderWidth?: number;
  /** 'all' (default) or a combination of t/b/l/r, e.g. 'tb' for top+bottom only */
  borderSides?: string;
  color?: string;
  lineWidth?: number;
  lineStyle?: number;
  opacity?: number;
  fontSize?: number;
  backgroundColor?: string;
  [key: string]: unknown;
}

export interface Visual {
  id: string;
  indicatorId: string;
  type: string;
  instrument?: string;
  timeframe?: string;
  startTime?: number | null;
  endTime?: number | null;
  availableAt?: number | null;
  visibleFrom?: number | null;
  visibleTo?: number | null;
  status?: string;
  style?: VisualStyle;
  extendRight?: boolean;
  top?: number | null;
  bottom?: number | null;
  price?: number | null;
  startPrice?: number | null;
  endPrice?: number | null;
  time?: number | null;
  text?: string | null;
  label?: string | null;
  /** draw the label even when bars are too thin for text (manual drawings) */
  alwaysLabel?: boolean;
  direction?: string | null;
  position?: string;
  shape?: string;
  points?: [number, number][];
  pane?: string;
  session?: string;
  point?: [number, number];
  [key: string]: unknown;
}

export interface CandleColor {
  time: number;
  color: string;
  wickColor?: string;
  borderColor?: string;
  indicatorId?: string;
  priority?: number;
}

export interface IndicatorParamSpec {
  default: unknown;
  type: string;
  label: string;
  min?: number;
  max?: number;
  step?: number;
  options?: [string, string][];
  help?: string;
}

export interface IndicatorDescriptor {
  id: string;
  name: string;
  version: string;
  description?: string;
  category?: string;
  params: Record<string, IndicatorParamSpec>;
  candlePriority?: number;
}

export interface StrategyDescriptor {
  id: string;
  name: string;
  version: string;
  description?: string;
  params: Record<string, IndicatorParamSpec>;
  indicators: Record<string, unknown>;
}

export interface InstrumentInfo {
  symbol: string;
  name: string;
  tickSize: number;
  tickValue: number;
  pointValue: number;
  feePerContract: number;
  venue: string;
  assetClass: string;
  baseTimeframes: string[];
}

export interface Trade {
  /** per-run sequence number (1..N); use `uid` to identify a trade globally */
  id: number;
  /** globally unique: `<backtestId>-<sequence>`, distinct across all backtests */
  uid: string;
  backtestId: string;
  instrument: string;
  direction: 'long' | 'short';
  qty: number;
  entryTime: number;
  entryPrice: number;
  stopLoss: number | null;
  takeProfit: number | null;
  exitTime: number;
  exitPrice: number;
  exitReason: string;
  points: number;
  dollars: number;
  grossDollars: number;
  rMultiple: number;
  commission: number;
  maePoints: number;
  mfePoints: number;
  durationSeconds: number;
  session: string | null;
  liquidityLevels: { session: string; side: string; level: number; sweptAt: number }[];
  sweepTime: number | null;
  chochTime: number | null;
  entryReason: string;
  exitDetail: string;
  /** every execution of the position (partials included), chronological */
  exits?: {
    time: number;
    price: number;
    qty: number;
    reason: string;
    points: number;
    gross: number;
    commission: number;
    net: number;
  }[];
  breakEvenTime?: number | null;
  breakEvenPrice?: number | null;
  initialQty?: number;
  initialStop?: number | null;
  meta: Record<string, unknown>;
}

export interface Statistics {
  trades: number;
  netProfit: number;
  grossProfit: number;
  grossLoss: number;
  grossNetProfit: number;
  totalCommission: number;
  winRate: number;
  wins: number;
  losses: number;
  profitFactor: number | null;
  expectancy: number;
  avgWin: number;
  avgLoss: number;
  payoffRatio: number | null;
  maxDrawdown: number;
  maxDrawdownPct: number;
  avgR: number | null;
  totalR: number | null;
  daysPositive: number;
  daysNegative: number;
  tradingDays: number;
  sharpe: number | null;
  rDistribution: Record<string, number>;
  monthly: Record<string, { trades: number; dollars: number; wins: number }>;
  calendar: Record<string, { dollars: number; trades: number }>;
  byDirection: Record<string, { trades: number; net: number; winRate: number; netPoints?: number }>;
  bySession: Record<string, { trades: number; dollars: number; wins: number; winRate: number }>;
  byExitReason: Record<string, { trades: number; dollars: number }>;
  drawdownCurve: { time: number; drawdown: number; equity: number; peak: number }[];
  initialBalance: number;
  finalEquity: number;
  returnPct: number;
  averageDurationSeconds?: number;
}

export interface EquityPoint {
  time: number;
  equity: number;
  balance: number;
  position: number;
}

export interface BacktestSummary {
  id: string;
  createdAt: number;
  strategyId: string;
  instrument: string;
  timeframe: string;
  start: number | null;
  end: number | null;
  netProfit: number | null;
  trades: number | null;
  winRate: number | null;
  profitFactor: number | null;
  maxDrawdown: number | null;
  meta: { bars?: number; trades?: number; cancelled?: boolean; durationSeconds?: number };
  /** strategy parameters of the run (RR, swing length, ...) */
  strategyParams?: Record<string, unknown>;
}
