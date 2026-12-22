"""
FOCUS validation layer: checks that a normalized table really is clean FOCUS data.

Rules (docs/focus_mapping.md, section 4):
   1  Schema: every FOCUS column exists with the right type, no unexpected columns
   2  Allowed values: ChargeCategory, PricingCategory, ServiceCategory
   3  Required columns are never NULL
   4  ChargePeriodEnd is after ChargePeriodStart
   5  EffectiveCost <= ListCost (+ rounding tolerance) for Usage rows
   6  Reconciliation: total BilledCost equals the raw total        (needs raw totals)
   7  Row count equals the raw row count                           (needs raw totals)
   8  Usage rows have ConsumedQuantity and ConsumedUnit
   9  ChargePeriodStart lies inside its billing period
  10  Only Credit rows may have negative cost
  11  Tags are a canonical JSON object (compact, sorted keys)

Usage (from repo root, after the pipelines have run):
    python -m focus.validate                       # small dataset vs data/raw
    python -m focus.validate --scale               # 10M-row dataset vs data/scale/raw
    python -m focus.validate --report docs/validation_report.md

Exit code is 0 when every rule passes, 1 otherwise, so it can gate a build.
"""
import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from focus.common import ROOT
from focus.schema import (
    ALLOWED_CHARGE_CATEGORY, ALLOWED_PRICING_CATEGORY, ALLOWED_SERVICE_CATEGORY, FOCUS_SCHEMA,
)

COST_TOLERANCE = 0.001           # rule 5: absorbs rounding of independently rounded fields
RECONCILE_TOLERANCE = 0.01       # rule 6: USD

REQUIRED_NOT_NULL = [
    "ProviderName", "BillingAccountId", "ChargePeriodStart", "ChargePeriodEnd", "ChargeCategory",
    "ServiceCategory", "ListCost", "BilledCost", "EffectiveCost", "BillingCurrency", "Tags",
]

RULE_NAMES = {
    1: "Schema (columns and types)",
    2: "Allowed values",
    3: "Required columns not NULL",
    4: "Charge period end after start",
    5: "EffectiveCost <= ListCost (usage rows)",
    6: "Reconciliation: BilledCost total",
    7: "Reconciliation: row count",
    8: "Usage rows have quantity and unit",
    9: "Charge period inside billing period",
    10: "Only credits are negative",
    11: "Tags are canonical JSON",
}


@dataclass
class Check:
    rule: int
    status: str = "PASS"          # PASS | FAIL | SKIP
    failed: int = 0               # number of offending rows (or problems for rules 1, 6, 7)
    detail: str = ""

    @property
    def name(self) -> str:
        return RULE_NAMES[self.rule]


@dataclass
class Report:
    rows: int = 0
    billed_total: float = 0.0
    checks: dict = field(default_factory=dict)

    # ---- construction helpers
    def _set(self, rule: int, failed: int, detail: str = "") -> None:
        self.checks[rule] = Check(rule, "FAIL" if failed else "PASS", failed, detail if failed else "")

    def _skip(self, rule: int, why: str) -> None:
        self.checks[rule] = Check(rule, "SKIP", 0, why)

    # ---- results
    @property
    def ok(self) -> bool:
        return all(c.status != "FAIL" for c in self.checks.values())

    def failures(self) -> list:
        return [c for c in sorted(self.checks.values(), key=lambda c: c.rule) if c.status == "FAIL"]

    def failures_text(self) -> str:
        return "; ".join(f"rule {c.rule} ({c.name}): {c.failed:,} failing - {c.detail}" for c in self.failures())

    def raise_if_failed(self) -> None:
        if not self.ok:
            raise ValueError("FOCUS validation failed: " + self.failures_text())

    # ---- combine partitions
    def merge(self, other: "Report") -> "Report":
        self.rows += other.rows
        self.billed_total += other.billed_total
        for rule, c in other.checks.items():
            mine = self.checks.get(rule)
            if mine is None:
                self.checks[rule] = Check(c.rule, c.status, c.failed, c.detail)
                continue
            mine.failed += c.failed
            if c.status == "FAIL":
                mine.status = "FAIL"
                mine.detail = mine.detail or c.detail
            elif mine.status == "SKIP" and c.status == "PASS":
                mine.status = "PASS"
        return self

    # ---- dataset-level rules 6 and 7
    def check_reconciliation(self, expected_rows: int, expected_total: float,
                             tol: float = RECONCILE_TOLERANCE) -> "Report":
        diff = abs(self.billed_total - expected_total)
        self._set(6, int(diff > tol),
                  f"expected {expected_total:,.2f}, got {self.billed_total:,.2f} (diff {diff:,.4f})")
        self._set(7, int(self.rows != expected_rows),
                  f"expected {expected_rows:,} rows, got {self.rows:,}")
        return self

    # ---- output
    def summary(self) -> str:
        lines = [f"FOCUS validation: {self.rows:,} rows", ""]
        for rule in sorted(RULE_NAMES):
            c = self.checks.get(rule) or Check(rule, "SKIP", 0, "not run (no raw totals given)")
            extra = f"  {c.failed:,} failing" if c.status == "FAIL" else ""
            note = f"  [{c.detail}]" if c.detail and c.status in ("FAIL", "SKIP") else ""
            lines.append(f"  {c.status:<4} {rule:>2}  {c.name}{extra}{note}")
        verdict = "ALL RULES PASSED" if self.ok else "VALIDATION FAILED"
        return "\n".join(lines) + f"\n\n{verdict}"

    def to_markdown(self) -> str:
        out = ["# FOCUS validation report", "", f"Rows validated: {self.rows:,}",
               f"BilledCost total: {self.billed_total:,.2f} USD", "",
               "| Rule | Check | Status | Failing | Note |", "|---:|---|:---:|---:|---|"]
        for rule in sorted(RULE_NAMES):
            c = self.checks.get(rule) or Check(rule, "SKIP", 0, "no raw totals given")
            out.append(f"| {rule} | {c.name} | {c.status} | {c.failed:,} | {c.detail} |")
        out += ["", f"**Result: {'all rules passed' if self.ok else 'validation failed'}**", ""]
        return "\n".join(out)


# ---------------------------------------------------------------- the rules
def _count(mask: pa.Array) -> int:
    """Number of True values (NULL counts as False)."""
    return int(pc.sum(pc.cast(pc.fill_null(mask, False), pa.int64())).as_py() or 0)


def _sample(values, limit: int = 5) -> str:
    vals = [str(v) for v in values[:limit]]
    return ", ".join(vals) + (" ..." if len(values) > limit else "")


def validate_table(table: pa.Table) -> Report:
    """Run the row-level rules (1-5 and 8-11) on one table."""
    rep = Report(rows=table.num_rows)

    # rule 1: schema
    problems = []
    for f in FOCUS_SCHEMA:
        if f.name not in table.column_names:
            problems.append(f"missing {f.name}")
        elif table.schema.field(f.name).type != f.type:
            problems.append(f"{f.name} is {table.schema.field(f.name).type}, expected {f.type}")
    extra = [n for n in table.column_names if n not in FOCUS_SCHEMA.names]
    problems += [f"unexpected column {n}" for n in extra]
    rep._set(1, len(problems), _sample(problems))
    if any(p.startswith("missing") or " is " in p for p in problems):
        for rule in (2, 3, 4, 5, 8, 9, 10, 11):
            rep._skip(rule, "schema invalid")
        return rep

    c = {name: table[name].combine_chunks() for name in FOCUS_SCHEMA.names}
    usage = pc.equal(c["ChargeCategory"], "Usage")
    rep.billed_total = float(pc.sum(c["BilledCost"]).as_py() or 0.0)

    # rule 2: allowed values (NULL is allowed here; rule 3 handles required columns)
    bad_total, bad_detail = 0, []
    for col, allowed in (("ChargeCategory", ALLOWED_CHARGE_CATEGORY),
                         ("PricingCategory", ALLOWED_PRICING_CATEGORY),
                         ("ServiceCategory", ALLOWED_SERVICE_CATEGORY)):
        bad = pc.and_(pc.is_valid(c[col]),
                      pc.invert(pc.is_in(c[col], value_set=pa.array(sorted(allowed), pa.string()))))
        n = _count(bad)
        if n:
            bad_total += n
            bad_detail.append(f"{col}: {_sample(pc.unique(pc.filter(c[col], bad)).to_pylist())}")
    rep._set(2, bad_total, "; ".join(bad_detail))

    # rule 3: required columns not NULL
    nulls = {col: c[col].null_count for col in REQUIRED_NOT_NULL if c[col].null_count}
    rep._set(3, sum(nulls.values()), ", ".join(f"{k}: {v:,} NULL" for k, v in nulls.items()))

    # rule 4: end after start
    rep._set(4, _count(pc.less_equal(c["ChargePeriodEnd"], c["ChargePeriodStart"])),
             "ChargePeriodEnd <= ChargePeriodStart")

    # rule 5: effective <= list (+ tolerance), usage rows only
    over = pc.and_(usage, pc.greater(c["EffectiveCost"], pc.add(c["ListCost"], COST_TOLERANCE)))
    rep._set(5, _count(over), f"EffectiveCost exceeds ListCost by more than {COST_TOLERANCE}")

    # rule 8: usage rows carry quantity and unit
    missing_qty = pc.and_(usage, pc.or_(pc.is_null(c["ConsumedQuantity"]), pc.is_null(c["ConsumedUnit"])))
    rep._set(8, _count(missing_qty), "Usage row without ConsumedQuantity or ConsumedUnit")

    # rule 9: charge period inside billing period
    outside = pc.or_(pc.less(c["ChargePeriodStart"], c["BillingPeriodStart"]),
                     pc.greater_equal(c["ChargePeriodStart"], c["BillingPeriodEnd"]))
    rep._set(9, _count(outside), "ChargePeriodStart outside [BillingPeriodStart, BillingPeriodEnd)")

    # rule 10: only credits may be negative
    negative = pc.or_(pc.less(c["BilledCost"], 0), pc.less(c["EffectiveCost"], 0))
    rep._set(10, _count(pc.and_(negative, pc.not_equal(c["ChargeCategory"], "Credit"))),
             "negative cost on a non-Credit row")

    # rule 11: canonical tag JSON (few distinct values, so check each distinct value once)
    bad_tags = []
    for v in pc.unique(c["Tags"]).to_pylist():
        if v is None:
            continue
        try:
            obj = json.loads(v)
            canonical = isinstance(obj, dict) and v == json.dumps(obj, sort_keys=True, separators=(",", ":"))
        except ValueError:
            canonical = False
        if not canonical:
            bad_tags.append(v)
    n_bad = _count(pc.is_in(c["Tags"], value_set=pa.array(bad_tags, pa.string()))) if bad_tags else 0
    rep._set(11, n_bad, "not canonical JSON: " + _sample(bad_tags))

    rep._skip(6, "needs raw totals")
    rep._skip(7, "needs raw totals")
    return rep


# ---------------------------------------------------------------- raw totals (independent of the mappers)
def raw_expectations(raw_root: Path):
    """Return (row_count, expected BilledCost total) computed directly from the raw files."""
    rows, total = 0, 0.0
    aws_cols = ["line_item_line_item_type", "line_item_unblended_cost", "savings_plan_savings_plan_effective_cost"]
    for f in sorted((Path(raw_root) / "aws").rglob("*.parquet")):
        t = pq.ParquetFile(f).read(columns=aws_cols)
        is_sp = pc.equal(t["line_item_line_item_type"], "SavingsPlanCoveredUsage")
        total += pc.sum(pc.filter(t["line_item_unblended_cost"], pc.invert(is_sp))).as_py() or 0.0
        total += pc.sum(pc.filter(t["savings_plan_savings_plan_effective_cost"], is_sp)).as_py() or 0.0
        rows += t.num_rows
    for f in sorted((Path(raw_root) / "azure").rglob("*.parquet")):
        t = pq.ParquetFile(f).read(columns=["CostInBillingCurrency"])
        total += pc.sum(t["CostInBillingCurrency"]).as_py() or 0.0
        rows += t.num_rows
    return rows, float(total)


# ---------------------------------------------------------------- CLI
def validate_path(focus: Path, raw_root: Path | None) -> Report:
    focus = Path(focus)
    files = [focus] if focus.is_file() else sorted(focus.rglob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"No parquet files found at {focus}")
    report = Report()
    for f in files:
        report.merge(validate_table(pq.ParquetFile(f).read()))
    if raw_root is not None and Path(raw_root).exists():
        report.check_reconciliation(*raw_expectations(raw_root))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate FOCUS-normalized data")
    ap.add_argument("--focus", help="a FOCUS parquet file, or a folder of partitions")
    ap.add_argument("--raw", help="folder containing the raw aws/ and azure/ data, for rules 6 and 7")
    ap.add_argument("--scale", action="store_true", help="use the 10M-row dataset paths")
    ap.add_argument("--report", help="also write a markdown report to this path")
    a = ap.parse_args()

    if a.scale:
        focus, raw = ROOT / "data" / "scale" / "focus", ROOT / "data" / "scale" / "raw"
    else:
        focus, raw = ROOT / "data" / "focus" / "focus_all.parquet", ROOT / "data" / "raw"
    focus = Path(a.focus) if a.focus else focus
    raw = Path(a.raw) if a.raw else raw

    report = validate_path(focus, raw)
    print(report.summary())
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(report.to_markdown(), encoding="utf-8")
        print(f"\nReport written to {a.report}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
