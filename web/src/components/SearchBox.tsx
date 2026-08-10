import { useEffect, useId, useRef, useState } from "react";
import { searchTickers, type SearchResult } from "../lib/api";

interface SearchBoxProps {
  onSelect: (ticker: string) => void;
  currentTicker?: string;
  disabled?: boolean;
  placeholder?: string;
  submitLabel?: string;
}

export default function SearchBox({
  onSelect,
  currentTicker,
  disabled,
  placeholder = "Search ticker or company",
  submitLabel = "Open",
}: SearchBoxProps) {
  const [query, setQuery] = useState(currentTicker ?? "");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const listId = useId();
  const requestVersion = useRef(0);

  useEffect(() => {
    if (currentTicker) setQuery(currentTicker);
  }, [currentTicker]);

  useEffect(() => {
    const trimmed = query.trim();
    const version = ++requestVersion.current;
    if (trimmed.length < 1 || trimmed.toUpperCase() === currentTicker) {
      setResults([]);
      setOpen(false);
      setActiveIndex(-1);
      setSearchError("");
      setSearching(false);
      return;
    }

    const controller = new AbortController();
    const timeout = window.setTimeout(async () => {
      if (version !== requestVersion.current || controller.signal.aborted) return;
      setSearching(true);
      setSearchError("");
      try {
        const nextResults = await searchTickers(trimmed, controller.signal);
        if (version !== requestVersion.current || controller.signal.aborted) return;
        setResults(nextResults);
        setActiveIndex(nextResults.length ? 0 : -1);
        setOpen(true);
      } catch (error) {
        if (
          version !== requestVersion.current
          || controller.signal.aborted
          || (error instanceof DOMException && error.name === "AbortError")
        ) return;
        setSearchError(error instanceof Error ? error.message : "Ticker search is unavailable");
        setResults([]);
        setActiveIndex(-1);
        setOpen(true);
      } finally {
        if (version === requestVersion.current) setSearching(false);
      }
    }, 220);

    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [query, currentTicker]);

  function choose(result: SearchResult) {
    setQuery(result.ticker);
    setOpen(false);
    setResults([]);
    onSelect(result.ticker);
  }

  function submit() {
    const match = results[activeIndex] ?? results[0];
    if (open && match) {
      choose(match);
      return;
    }
    const ticker = query.trim().toUpperCase();
    if (ticker) {
      setQuery(ticker);
      setOpen(false);
      onSelect(ticker);
    }
  }

  return (
    <div
      className="ticker-search"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <div className="ticker-search__field">
        <svg aria-hidden="true" className="ticker-search__icon" viewBox="0 0 24 24">
          <circle cx="10.8" cy="10.8" r="6.3" />
          <path d="m16 16 4 4" />
        </svg>
        <label className="sr-only" htmlFor="ticker-search-input">Search ticker or company</label>
        <input
          id="ticker-search-input"
          value={query}
          disabled={disabled}
          role="combobox"
          aria-autocomplete="list"
          aria-controls={open ? listId : undefined}
          aria-expanded={open}
          aria-activedescendant={open && activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
          autoComplete="off"
          placeholder={placeholder}
          onChange={(event) => {
            requestVersion.current += 1;
            setQuery(event.target.value);
            setResults([]);
            setActiveIndex(-1);
            setOpen(false);
            setSearchError("");
            setSearching(false);
          }}
          onFocus={() => results.length && setOpen(true)}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setOpen(true);
              setActiveIndex((index) => Math.min(index + 1, results.length - 1));
            } else if (event.key === "ArrowUp") {
              event.preventDefault();
              setActiveIndex((index) => Math.max(index - 1, 0));
            } else if (event.key === "Enter") {
              event.preventDefault();
              submit();
            } else if (event.key === "Escape") {
              setOpen(false);
            }
          }}
        /> 
        <span className="sr-only" aria-live="polite">
          {searching ? "Searching" : ""}
        </span>
        <button type="button" className="ticker-search__submit" disabled={disabled || !query.trim()} onClick={submit}>
          <span>{submitLabel}</span>
          <svg className="ticker-search__submit-icon" aria-hidden="true" viewBox="0 0 20 20">
            <path d="M4 10h11M11 6l4 4-4 4" />
          </svg>
        </button>
      </div>

      {open && (
        <div className="ticker-search__popover">
          {searchError ? (
            <p className="ticker-search__message">{searchError}</p>
          ) : results.length ? (
            <ul id={listId} role="listbox" aria-label="Ticker suggestions">
              {results.map((result, index) => (
                <li role="presentation" key={`${result.ticker}-${result.cik}`}>
                  <button
                    id={`${listId}-${index}`}
                    type="button"
                    role="option"
                    aria-selected={index === activeIndex}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => choose(result)}
                  >
                    <strong>{result.ticker}</strong>
                    <span>{result.companyName}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : !searching ? (
            <p className="ticker-search__message">No matching U.S. issuer found.</p>
          ) : null}
        </div>
      )}
    </div>
  );
}
