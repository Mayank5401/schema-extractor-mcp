import pytest

from pydantic import ValidationError

from schema_extractor.schemas import (
    SCHEMAS,
    EarningsSummary,
    FinancialTable,
    InvestorRelease,
    NewsList,
)


def test_schema_registry():
    assert "news" in SCHEMAS
    assert SCHEMAS["news"] is NewsList
    assert {"investor_release", "earnings", "financial_table"} <= set(SCHEMAS)


def test_real_schemas_validate_content():
    release = InvestorRelease(
        company="Tesla",
        headline="Tesla Reports Record Quarterly Revenue",
        published_date="January 29, 2025",
    )
    assert release.company == "Tesla"

    earnings = EarningsSummary(company="Apple", period="Q1 2025", revenue="$124.3 billion")
    assert earnings.currency is None

    table = FinancialTable(title="Consolidated Statements", rows=[{"metric": "Revenue", "value": "$100"}])
    assert table.rows[0].period is None


@pytest.mark.parametrize("payload", [{"company": "", "headline": "Release"}, {"company": "Tesla", "headline": ""}])
def test_real_schema_rejects_empty_required_strings(payload):
    with pytest.raises(ValidationError):
        InvestorRelease.model_validate(payload)


def test_looks_empty():
    from schema_extractor.extractor import _looks_empty

    assert _looks_empty({"items": []}) is True
    assert _looks_empty({"name": None, "price": None}) is True
    assert _looks_empty({"items": [{"title": "x"}]}) is False
    assert _looks_empty({"items": [{"title": "  "}]} ) is True
    assert _looks_empty({"name": "", "price": None}) is True


@pytest.mark.skip(reason="integration: needs Ollama running or ANTHROPIC_API_KEY set")
@pytest.mark.asyncio
async def test_extract_live():
    from schema_extractor.extractor import extract

    out = await extract("https://example.com", schema="news")
    assert out is not None
