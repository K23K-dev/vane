"""Select only the daily values needed by a stock or ETF screen."""
from __future__ import annotations

from typing import NamedTuple

from fastapi import HTTPException

# Both markets store daily indicators under the same IDs. The contract test
# checks this set against calculate_metrics plus the daily candle pattern.
DAILY_FIELDS = frozenset("""
    S026 S026.20 S026.50 S026.90 S027 S027.126 S027.63 S028 S029 S030 S031 S033
    S034 S034.20 S034.50 S035 S035.20 S035.50 S036 S037 S037.180 S037.365 S037.7 S037.90 S037.ytd
    S038 S039 S039.20 S039.50 S039.90 S040 S041 S042 S043 S043.20 S043.50 S043.90 S045 S045.30 S045.7
    S046 S047 S048 S066 S066.down S067 S068 S069 S070 S071 S072 S073 S073.lower S073.upper
    S074 S074.bear S074.bull S075 S076 S077 S078 S078.minus S079 S079.lower S079.upper
    S080 S080.10 S080.100 S080.200 S080.30 S080.50 S081 S082 S082.a S082.b S082.base S082.leadingA
    S082.leadingB S083 S083.lower S083.upper S084 S085 S086 S086.histogram S086.signal S087 S088 S089
    S090 S090.r1 S090.r2 S090.r3 S090.r4 S090.r5 S090.s1 S090.s2 S090.s3 S090.s4 S090.s5
    S091 S091.r1 S091.r2 S091.r3 S091.r4 S091.s1 S091.s2 S091.s3 S091.s4 S092 S092.r1 S092.s1
    S093 S093.r1 S093.r2 S093.r3 S093.s1 S093.s2 S093.s3 S094 S094.r1 S094.r2 S094.r3 S094.r4
    S094.s1 S094.s2 S094.s3 S094.s4 S095 S096 S097 S097.10 S097.100 S097.200 S097.30 S097.50
    S098 S098.d S099 S099.d S100 S101 S103 S104
""".split())
_COLUMNS = {"S027": "beta_252", "S027.63": "beta_63", "S027.126": "beta_126", "S096": "rsi_14"}
# Keep key/value pairs below PostgreSQL's 100 function argument limit.
MAX_FIELDS = 48


class HistoryProjection(NamedTuple):
    fields: tuple[str, ...]
    previous: bool

    @classmethod
    def parse(cls, kind: str, fields: str | None, previous: bool) -> HistoryProjection | None:
        if fields is None and not previous:
            return None
        if kind != "history" or not fields:
            raise HTTPException(422, "Select daily history fields for this comparison.")
        keys = tuple(dict.fromkeys(fields.split(",")))
        if len(keys) > MAX_FIELDS or not DAILY_FIELDS.issuperset(keys):
            raise HTTPException(422, f"Choose up to {MAX_FIELDS} daily history fields.")
        return cls(keys, previous)

    def sql(self, *, postgres: bool) -> tuple[str, list[str]]:
        """Build one JSON patch in storage. Keep checked rows even if every value is null."""
        params = []
        build = "json_build_object" if postgres else "json_object"
        sections = []
        for section in (("metrics", "previous") if self.previous else ("metrics",)):
            pairs = []
            for key in self.fields:
                params.append(key)
                if postgres:
                    column = _COLUMNS.get(key) if section == "metrics" else None
                    if column is None:
                        column = f"history_patch->'{section}'->%s::text"
                        params.append(key)
                    pairs.append(f"%s::text, {column}")
                else:
                    # -> retains the original JSON precision and quotes dotted IDs literally.
                    pairs.append("?, payload -> ?")
                    params.append(f'$.{section}."{key}"')
            sections.append(f"'{section}', {build}({','.join(pairs)})")
        expression = f"{build}({','.join(sections)})"
        return expression + ("::text" if postgres else ""), params
