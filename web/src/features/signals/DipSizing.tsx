import { dipTiers, type DipTier } from "./signalPresets";
import "./DipSizing.css";

export function AddSize({tier}:{tier:DipTier}) {
  return <span className="add-size">
    <span className="add-meter" aria-hidden="true">
      {dipTiers.map(step => <i key={step.units} data-lit={step.units <= tier.units}/>)}
    </span>
    {tier.size}
  </span>;
}
