import dataclasses
import json
import urllib.error
from pathlib import Path

import pytest

from cloud_cost_anomaly import cli
from cloud_cost_anomaly.detect import Settings, scan
from cloud_cost_anomaly.loader import read_costs_file
from cloud_cost_anomaly.notify import NotifyError, build_payload, send

EXAMPLE = str(Path(__file__).resolve().parent.parent / "examples" / "daily_costs.csv")


@pytest.fixture(scope="module")
def scanned():
    settings = Settings()
    return scan(read_costs_file(EXAMPLE), settings), settings


def test_slack_payload_lists_anomalies(scanned):
    result, settings = scanned
    text = json.loads(build_payload(result, settings, "slack"))["text"]
    assert "4 found" in text
    assert "2025-03-28 AmazonEC2 / prod" in text
    assert "team=data" in text


def test_json_payload_is_full_report(scanned):
    result, settings = scanned
    assert len(json.loads(build_payload(result, settings, "json"))["anomalies"]) == 4


def test_send_posts_once(scanned):
    result, settings = scanned
    calls = []
    assert send("https://hooks.example/x", result, settings,
                post=lambda u, b, t: calls.append((u, b, t)) or 200)
    assert calls[0][0] == "https://hooks.example/x"


def test_send_skips_when_nothing_flagged(scanned):
    result, settings = scanned
    empty = dataclasses.replace(result, anomalies=[])
    assert not send("https://h.example/x", empty, settings,
                    post=lambda *a: pytest.fail("should not post"))


def test_send_errors(scanned):
    result, settings = scanned
    with pytest.raises(NotifyError, match="must start with"):
        send("ftp://x", result, settings)

    def boom(*a):
        raise urllib.error.HTTPError("u", 500, "err", None, None)

    with pytest.raises(NotifyError, match="HTTP 500"):
        send("https://h.example/x", result, settings, post=boom)

    def down(*a):
        raise urllib.error.URLError("refused")

    with pytest.raises(NotifyError, match="could not reach"):
        send("https://h.example/x", result, settings, post=down)


def test_cli_uses_env_webhook(monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(cli, "send", lambda url, *a: sent.append(url) or True)
    monkeypatch.setenv("CLOUD_COST_ANOMALY_WEBHOOK", "https://h.example/env")
    assert cli.main(["scan", "--export", EXAMPLE]) == 0
    assert sent == ["https://h.example/env"]


def test_cli_webhook_failure_exit_1(monkeypatch, capsys):
    def fail(*a):
        raise NotifyError("webhook returned HTTP 404")

    monkeypatch.setattr(cli, "send", fail)
    assert cli.main(["scan", "--export", EXAMPLE, "--webhook-url", "https://h.example/x"]) == 1
    assert "HTTP 404" in capsys.readouterr().err
