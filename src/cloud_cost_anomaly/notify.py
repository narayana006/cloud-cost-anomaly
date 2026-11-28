"""Send a short anomaly summary to a Slack-compatible or generic JSON webhook."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable

from .detect import ScanResult, Settings
from .report import _label, _money, _signed, to_json

MAX_LISTED = 10


class NotifyError(Exception):
    """Raised when the webhook cannot be reached or rejects the message."""


def slack_text(result: ScanResult, settings: Settings) -> str:
    n = len(result.anomalies)
    lines = [
        f"*Cloud cost anomalies: {n} found* "
        f"({result.scan_start} to {result.last_day}, grouped by {' + '.join(settings.group_by)})"
    ]
    for a in result.anomalies[:MAX_LISTED]:
        line = (f"• {a.day} {_label(a.group)}: {_money(a.cost)} vs baseline "
                f"{_money(a.baseline)} ({_signed(a.change)})")
        if a.contributors:
            c = a.contributors[0]
            line += f", mostly `{_label(c.key)}` ({c.share_pct:.0f}%)"
        lines.append(line)
    if n > MAX_LISTED:
        lines.append(f"…and {n - MAX_LISTED} more. Run the scan for the full report.")
    return "\n".join(lines)


def build_payload(result: ScanResult, settings: Settings, style: str) -> bytes:
    if style == "slack":
        return json.dumps({"text": slack_text(result, settings)}).encode("utf-8")
    return to_json(result, settings).encode("utf-8")


def _post(url: str, body: bytes, timeout: float) -> int:
    request = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.status


def send(
    url: str,
    result: ScanResult,
    settings: Settings,
    style: str = "slack",
    timeout: float = 10.0,
    post: Callable[[str, bytes, float], int] = _post,
) -> bool:
    """POST the summary. Returns False without sending when nothing was flagged."""
    if not url.startswith(("https://", "http://")):
        raise NotifyError("webhook URL must start with https:// or http://")
    if not result.anomalies:
        return False
    try:
        status = post(url, build_payload(result, settings, style), timeout)
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"webhook returned HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise NotifyError(f"could not reach webhook: {getattr(exc, 'reason', exc)}") from None
    if not 200 <= status < 300:
        raise NotifyError(f"webhook returned HTTP {status}")
    return True
