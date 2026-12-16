import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import symbols from "../lib/symbols.json";
import { displayTicker, normalizeTicker, yahooTicker } from "../lib/ticker";
import { usePopover } from "../lib/usePopover";
import "./TickerInput.css";

const shortcuts = ["SPY", "QQQ", "AAPL", "NVDA", "MSFT", "TSLA", "AMZN", "AMD", "META", "GOOGL", "IWM"];
const names: Record<string, string> = symbols;
const directory = [...new Set([...shortcuts, ...Object.keys(names)])];
const byName = new Map(directory.map(ticker => [names[ticker].toLowerCase(), ticker]));

// Match locally so typing never requests prices or option chains.
function suggestions(value: string) {
  const symbol = yahooTicker(value);
  if (!symbol) return shortcuts.slice(0, 6);
  const query = value.trim().toLowerCase();
  const prefix: string[] = [], companies: string[] = [], other: string[] = [];
  for (const ticker of directory) {
    const name = names[ticker].toLowerCase();
    if (ticker === symbol) prefix.unshift(ticker);
    else if (ticker.startsWith(symbol)) prefix.push(ticker);
    else if (name === query) companies.unshift(ticker);
    else if (name.startsWith(query)) companies.push(ticker);
    else if (query.length > 1 && name.includes(query)) other.push(ticker);
  }
  return [...prefix, ...companies, ...other].slice(0, 6);
}

function companyTicker(value: string) {
  if (!names[yahooTicker(value)]) return byName.get(value.trim().toLowerCase());
}

export function submittedTicker(value: string) {
  return companyTicker(value) ?? normalizeTicker(value);
}

type Props = {
  value: string;
  label: string;
  onChange: (value: string) => void;
  onSelect: (symbol: string) => void;
  onCancel?: () => void;
  errorId?: string;
  placeholder?: string;
};

export default function TickerInput({value, label, onChange, onSelect, onCancel, errorId, placeholder = "Ticker"}: Props) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [open, setOpen] = usePopover(input, list, {matchWidth: true, maxHeight: 296});
  const [active, setActive] = useState(-1);
  const matches = useMemo(() => open ? suggestions(value) : [], [open, value]);
  function show() {
    setActive(-1);
    setOpen(true);
  }
  function choose(ticker: string) {
    setOpen(false);
    onSelect(ticker);
  }
  useLayoutEffect(() => {
    const menu = list.current;
    if (!menu) return;
    if (active < 0) menu.scrollTop = 0;
    else menu.children[active]?.scrollIntoView?.({block: "nearest"});
  }, [active, open]);

  return <>
    <input ref={input} type="text" role="combobox" aria-label={label} value={value} placeholder={placeholder}
      aria-autocomplete="list" aria-expanded={open} aria-controls={open ? id : undefined}
      aria-activedescendant={matches[active] ? id + "-" + active : undefined}
      aria-invalid={!!errorId} aria-describedby={errorId} spellCheck={false} autoComplete="off"
      autoCapitalize="characters" enterKeyHint="search"
      onFocus={event => { event.currentTarget.select(); show(); }}
      onClick={() => { if (!open) show(); }}
      onBlur={() => setOpen(false)}
      onChange={event => { onChange(event.target.value); show(); }}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape") {
          event.preventDefault();
          setOpen(false);
          onCancel?.();
        } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          const size = open ? matches.length : suggestions(value).length;
          if (!size) return;
          const down = event.key === "ArrowDown";
          setActive(!open || active < 0 ? (down ? 0 : size - 1) : (active + (down ? 1 : -1) + size) % size);
          setOpen(true);
        } else if (event.key === "Enter") {
          const selection = matches[active] ?? companyTicker(value);
          if (selection) {
            event.preventDefault();
            choose(selection);
          } else setOpen(false);
        }
      }}/>
    {open && createPortal(<div ref={list} id={id} className="popover ticker-list" role="listbox" aria-label="Ticker suggestions">
      {matches.map((ticker, index) => <div key={ticker} id={id + "-" + index} role="option"
        aria-selected={index === active} onMouseDown={event => event.preventDefault()} onClick={() => choose(ticker)}>
        <strong>{displayTicker(ticker)}</strong><span>{names[ticker]}</span>
      </div>)}
      {!matches.length && <div role="option" aria-disabled="true">
        {normalizeTicker(value) ? "No matches in this list. You can still enter the ticker." : "No matching stocks or ETFs."}
      </div>}
    </div>, document.body)}
  </>;
}
