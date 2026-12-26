import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, Search } from "lucide-react";
import { displayTicker, normalizeTicker } from "../lib/ticker";
import { companyTicker, suggestions } from "../lib/tickerSearch";
import { usePopover } from "../lib/usePopover";
import "./TickerInput.css";

export function TickerSearch({ ticker, onSelect, label, action }: {
  ticker: string; onSelect: (ticker: string) => void; label: string; action: string;
}) {
  const [draft, setDraft] = useState(ticker);
  const [invalid, setInvalid] = useState(false);
  const messageId = useId();
  function choose(next: string) {
    setDraft(next);
    setInvalid(false);
    onSelect(next);
  }
  return <form className="ticker-search" role="search" aria-label={label} onSubmit={event => {
    event.preventDefault();
    const company = companyTicker(draft);
    const next = company === undefined ? normalizeTicker(draft) : company;
    if (!next) { setInvalid(true); return; }
    choose(next);
  }}>
    <div className="ticker-search-field">
      <Search size={16} aria-hidden="true"/>
      <TickerInput label="Stock or ETF ticker" placeholder="Ticker or name" value={draft}
        errorId={invalid ? messageId : undefined} onSelect={choose}
        onChange={value => { setDraft(value); setInvalid(false); }}
        onCancel={() => { setDraft(ticker); setInvalid(false); }}/>
      <button type="submit" aria-label={action} title={action}><ArrowRight size={16} aria-hidden="true"/></button>
    </div>
    {invalid && <span className="ticker-error" role="alert" id={messageId}>Choose a suggestion or enter a ticker like AAPL or BRK.B.</span>}
  </form>;
}

type Props = {
  value: string;
  label: string;
  onChange: (value: string) => void;
  onSelect: (symbol: string) => void;
  onCancel?: () => void;
  errorId?: string;
  placeholder?: string;
  suggest?: (value: string) => {ticker: string; name: string; label?: string}[];
};

export default function TickerInput({
  value, label, onChange, onSelect, onCancel, errorId, placeholder = "Ticker", suggest = suggestions,
}: Props) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [open, setOpen] = usePopover(input, list, {matchWidth: true, maxHeight: 296});
  const [active, setActive] = useState(-1);
  const matches = useMemo(() => open ? suggest(value) : [], [open, value, suggest]);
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
          const size = open ? matches.length : suggest(value).length;
          if (!size) return;
          const down = event.key === "ArrowDown";
          setActive(!open || active < 0 ? (down ? 0 : size - 1) : (active + (down ? 1 : -1) + size) % size);
          setOpen(true);
        } else if (event.key === "Enter") {
          const selection = matches[active]?.ticker ?? companyTicker(value);
          if (selection) {
            event.preventDefault();
            choose(selection);
          } else setOpen(false);
        }
      }}/>
    {open && createPortal(<div ref={list} id={id} className="popover ticker-list" role="listbox" aria-label="Ticker suggestions">
      {matches.map(({ticker, name, label}, index) => <div key={ticker} id={id + "-" + index} role="option"
        aria-selected={index === active} onMouseDown={event => event.preventDefault()} onClick={() => choose(ticker)}>
        <strong>{label ?? displayTicker(ticker)}</strong><span>{name}</span>
      </div>)}
      {!matches.length && <div role="option" aria-disabled="true">
        {normalizeTicker(value) ? "No matches in this list. You can still enter the ticker." : "No matching stocks or ETFs."}
      </div>}
    </div>, document.body)}
  </>;
}
