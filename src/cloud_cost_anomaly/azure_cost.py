"""Adapter for Azure Cost Management exports saved as CSV.

Reads the "actual cost" export (or a Cost analysis download) and turns each row
into a :class:`~cloud_cost_anomaly.loader.CostRow`. Header names are matched
case-insensitively and ignoring spaces, underscores and punctuation, so
``MeterCategory``, ``meter_category`` and ``Meter Category`` all work.

Columns used (first match wins):

    Date | UsageDateTime | UsageDate      -> day (YYYY-MM-DD or MM/DD/YYYY)
    MeterCategory | ServiceName | ConsumedService -> service
    SubscriptionId | SubscriptionGuid | SubscriptionName -> account
    CostInBillingCurrency | PreTaxCost | Cost | CostUSD  -> cost
    Tags (optional)                          -> tag, only when a tag key is requested
"""

from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime
from typing import IO

from .loader import UNTAGGED, CostFileError, CostRow


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_CANDIDATES = {
    "date": ("date", "usagedatetime", "usagedate", "billingperiodstartdate"),
    "service": ("metercategory", "servicename", "consumedservice"),
    "account": ("subscriptionid", "subscriptionguid", "subscriptionname"),
    "cost": ("costinbillingcurrency", "pretaxcost", "cost", "costusd"),
}


def _parse_day(text: str, line_no: int) -> date:
    text = text.strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    for fmt in ("%m/%d/%Y", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise CostFileError(f"line {line_no}: date {text!r} is not YYYY-MM-DD or MM/DD/YYYY")


def _parse_tags(text: str, line_no: int) -> dict[str, str]:
    """Tags arrive as JSON ('{"team": "data"}') or as a brace-less fragment ('"team": "data"')."""
    text = text.strip()
    if not text or text == "null":
        return {}
    if not text.startswith("{"):
        text = "{" + text + "}"
    try:
        value = json.loads(text)
    except ValueError:
        raise CostFileError(f"line {line_no}: Tags is not valid JSON") from None
    if not isinstance(value, dict):
        raise CostFileError(f"line {line_no}: Tags must be a JSON object")
    return {str(k): str(v) for k, v in value.items()}


def read_azure_cost(handle: IO[str], tag_key: str | None = None) -> list[CostRow]:
    """Parse an Azure Cost Management CSV export from an open text file.

    ``tag_key`` such as ``team`` takes the matching entry of the ``Tags`` column
    as the row's tag, shown as ``team=<value>``.
    """
    reader = csv.DictReader(handle)
    if reader.fieldnames is None:
        raise CostFileError("cost file is empty (no header row)")
    header = {_norm(name): name for name in reader.fieldnames if name}

    columns: dict[str, str] = {}
    missing = []
    for label, keys in _CANDIDATES.items():
        found = next((header[k] for k in keys if k in header), None)
        if found is None:
            missing.append(label)
        else:
            columns[label] = found
    if missing:
        raise CostFileError(
            "not an Azure cost export CSV, missing column(s): " + ", ".join(missing)
        )
    tags_col = header.get("tags")
    if tag_key and tags_col is None:
        raise CostFileError(f"tag {tag_key!r} requested but the file has no 'Tags' column")

    rows: list[CostRow] = []
    for line_no, raw in enumerate(reader, start=2):
        if not any(v.strip() for v in raw.values() if isinstance(v, str)):
            continue
        raw_cost = (raw[columns["cost"]] or "").strip()
        try:
            cost = float(raw_cost)
        except ValueError:
            raise CostFileError(f"line {line_no}: cost {raw_cost!r} is not a number") from None
        if cost != cost or cost in (float("inf"), float("-inf")):
            raise CostFileError(f"line {line_no}: cost must be a finite number")
        tag = UNTAGGED
        if tag_key and tags_col:
            value = _parse_tags(raw.get(tags_col) or "", line_no).get(tag_key)
            if value:
                tag = f"{tag_key}={value}"
        rows.append(
            CostRow(
                day=_parse_day(raw[columns["date"]] or "", line_no),
                service=(raw[columns["service"]] or "").strip() or "(unknown)",
                account=(raw[columns["account"]] or "").strip() or "(unknown)",
                tag=tag,
                cost=cost,
            )
        )
    return rows


def read_azure_cost_file(path: str, tag_key: str | None = None) -> list[CostRow]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return read_azure_cost(handle, tag_key)
