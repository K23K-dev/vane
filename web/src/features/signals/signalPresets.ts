import type { Rule } from "./conditions";

export type Filter = Omit<Rule, "value"> & {enabled:boolean; value:string};
export type StudySetup = {filters:Filter[]; skipOverlaps:boolean; lastCustom?:Filter[]};

// The two volatility variants share the same step as the corresponding SPX dip.
export const dipTiers = [
  {drop:5, size:"Small add", units:1},
  {drop:10, size:"Regular add", units:2},
  {drop:15, size:"Larger add", units:3},
] as const;
export type DipTier = typeof dipTiers[number];

function dip(tier:DipTier, vix?:number) {
  const {drop} = tier;
  const filters:Filter[] = [
    {metric:"drawdown", op:"below", value:String(drop), enabled:true},
    {metric:"vix", op:"above", value:String(vix ?? 25), enabled:vix != null},
    {metric:"cape", op:"above", value:"35", enabled:false},
  ];
  const label = drop + "% dip" + (vix == null ? "" : " + VIX > " + vix);
  return {value:label, label, filters, drop, vix, tier};
}

const [small, regular, larger] = dipTiers;
export const defaultPreset = dip(regular, 25);
export const presets = [dip(small), dip(regular), defaultPreset, dip(larger), dip(larger, 30)];

export function matchingPreset(filters:Filter[]) {
  return presets.find(preset => preset.filters.every(expected => {
    const current = filters.find(f => f.metric === expected.metric);
    return current?.enabled === expected.enabled && (!current.enabled ||
      (current.op === expected.op && Number(current.value) === Number(expected.value)));
  }));
}
