# Legacy screener CSV and saved screens

The [current screener](implementation.md) has no import, export, save or open menu. The picker uses data supplied by Vane. The 18 audit fields without a verified source remain unavailable.

The screener leaves previously saved screens and starred symbols untouched in browser storage. It no longer reads or writes the named screens under `vane.screener.presets.<asset>.v1` or the former Watchlist keys `vane.screener.saved.v1`, `vane.screener.etfs.saved.v1` and `vane.screener.bonds.saved.v1`.

## Historical format

The three CSV templates covered 82 field IDs across 25 stock, four ETF and 53 bond fields. The catalog distinguishes source fields such as `S013` from their legacy local variants such as `S013.csv`. CSV headers used the original ID. The [parser](../../web/src/features/screener/importValues.ts) retains the validation rules below.

The identifier column was `symbol` for stocks and ETFs, `CUSIP` for Treasuries or `holding_id` for LQD and HYG. Each record also needed `as_of` and at least one metric column. The [holding ID](corporates.md) is specific to the fund and its reported terms.

## Data contract

- Maximum 1 MiB. A UTF-8 BOM, quoted commas, doubled quotation marks and embedded line breaks are supported. Each record must contain exactly one cell per header.
- Every row must match a security in the current list and its `as_of` must match the screen date in `YYYY-MM-DD` form. The date describes when the values were known. An event date such as an IPO can differ. Symbols are case insensitive and a period matches the share-class hyphen.
- Only the current asset’s imported field IDs are accepted. Duplicate columns or instruments, unknown identifiers, invalid values or a completely empty set of values block the whole batch. Provider fields cannot be overwritten.
- Use decimal numbers without thousands separators or currency symbols. Use full USD for money, plain multiples for ratios, and percentage points for percentages. Both `5` and `5%` mean five percent in a percent column. Values must be finite and within JavaScript’s safe integer magnitude. Counts of shares and shareholders must be nonnegative integers. IPO offer price must be positive.
- Use `yes/no`, `true/false` or `1/0` for flags and valid ISO calendar dates for dates. Text accepts up to 160 characters after trimming and collapsing whitespace. CFI codes require six letters. Blank cells stay missing. Zero and false are retained.
