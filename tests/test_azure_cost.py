import io
from datetime import date

import pytest

from cloud_cost_anomaly.azure_cost import read_azure_cost
from cloud_cost_anomaly.cli import main
from cloud_cost_anomaly.loader import UNTAGGED, CostFileError

EXPORT = (
    "Date,SubscriptionId,MeterCategory,Tags,CostInBillingCurrency\n"
    '03/01/2025,sub-a,Virtual Machines,"""team"": ""data"", ""env"": ""prod""",10.5\n'
    "2025-03-02,sub-a,Storage,,3\n"
    '03/03/2025,sub-b,Storage,"{""team"": ""web""}",-1.25\n'
)


def parse(text, **kw):
    return read_azure_cost(io.StringIO(text), **kw)


def test_parses_dates_services_and_costs():
    rows = parse(EXPORT)
    assert [r.day for r in rows] == [date(2025, 3, 1), date(2025, 3, 2), date(2025, 3, 3)]
    assert [r.service for r in rows] == ["Virtual Machines", "Storage", "Storage"]
    assert [r.cost for r in rows] == [10.5, 3.0, -1.25]
    assert all(r.tag == UNTAGGED for r in rows)


def test_tag_key_handles_braced_and_bare_json():
    tags = [r.tag for r in parse(EXPORT, tag_key="team")]
    assert tags == ["team=data", UNTAGGED, "team=web"]


def test_alternate_header_spelling():
    rows = parse("usage_date,subscription_guid,meter_category,pre_tax_cost\n2025-03-01,s,Compute,4\n")
    assert rows[0].account == "s" and rows[0].cost == 4.0


def test_errors():
    with pytest.raises(CostFileError, match="missing column"):
        parse("Date,Cost\n2025-03-01,1\n")
    with pytest.raises(CostFileError, match="no 'Tags' column"):
        parse("Date,SubscriptionId,MeterCategory,Cost\n2025-03-01,s,c,1\n", tag_key="team")
    with pytest.raises(CostFileError, match="not YYYY-MM-DD"):
        parse("Date,SubscriptionId,MeterCategory,Cost\nsoon,s,c,1\n")
    with pytest.raises(CostFileError, match="not a number"):
        parse("Date,SubscriptionId,MeterCategory,Cost\n2025-03-01,s,c,abc\n")


def test_cli_scans_azure_sample(capsys):
    code = main(["scan", "--source", "azure", "--tag-key", "team",
                 "--export", "examples/azure_cost_sample.csv", "--fail-on-anomaly"])
    out = capsys.readouterr().out
    assert code == 2
    assert "Virtual Machines" in out and "team=data" in out
