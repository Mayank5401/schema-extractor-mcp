"""Pydantic output schemas used by the extraction agent."""
from __future__ import annotations

from pydantic import BaseModel, Field


class NewsItem(BaseModel):
    title: str = Field(min_length=1)
    url: str | None = Field(None, description="Absolute link to the item, if present")
    date: str | None = Field(None, description="Publication date exactly as shown on the page")


class NewsList(BaseModel):
    items: list[NewsItem] = Field(min_length=1)


class NewsSelectorPlan(BaseModel):
    item_selector: str = Field(
        min_length=1, max_length=512, description="CSS selector matching each news item"
    )
    title_selector: str = Field(
        min_length=1, max_length=512, description="CSS selector for an item's title"
    )
    link_selector: str | None = Field(
        None, max_length=512, description="Optional CSS selector for an item's link"
    )
    date_selector: str | None = Field(
        None, max_length=512, description="Optional CSS selector for an item's date"
    )


class NewsSelectorExtraction(BaseModel):
    data: NewsList
    selectors: NewsSelectorPlan
    repaired: bool = Field(
        description="Whether a stale cached selector plan was regenerated"
    )


class Product(BaseModel):
    name: str = Field(min_length=1)
    price: str | None = Field(None, description="Price exactly as displayed")
    currency: str | None = Field(None, description="Currency code or symbol")
    in_stock: bool | None = None


class InvestorRelease(BaseModel):
    company: str = Field(min_length=1)
    headline: str = Field(min_length=1)
    published_date: str | None = Field(None, description="Publication date exactly as shown")
    summary: str | None = Field(None, description="Short factual summary from the release")
    url: str | None = Field(None, description="Canonical release URL, if present")


class EarningsSummary(BaseModel):
    company: str = Field(min_length=1)
    period: str | None = Field(None, description="Quarter or fiscal year, exactly as shown")
    revenue: str | None = Field(None, description="Revenue exactly as displayed")
    net_income: str | None = Field(None, description="Net income exactly as displayed")
    diluted_eps: str | None = Field(None, description="Diluted EPS exactly as displayed")
    currency: str | None = Field(None, description="Currency code or symbol")


class FinancialTableRow(BaseModel):
    metric: str = Field(min_length=1)
    value: str = Field(min_length=1)
    period: str | None = None


class FinancialTable(BaseModel):
    title: str = Field(min_length=1)
    currency: str | None = None
    rows: list[FinancialTableRow] = Field(min_length=1)


SCHEMAS: dict[str, type[BaseModel]] = {
    "news": NewsList,
    "product": Product,
    "investor_release": InvestorRelease,
    "earnings": EarningsSummary,
    "financial_table": FinancialTable,
}

# The fields that make a result useful for each schema, beyond its required identifier.
# If every key field comes back empty the agent asks the model to look again once; if they
# are still empty the page most likely holds a different kind of data, and the result is
# reported as mostly empty rather than retried until the budget runs out. Only figures
# count: small models fill text fields such as the period with filler ("Quarter") on pages
# that have no earnings at all. Net income is left out because many releases (Apple's
# among them) do not state it in the text.
# Schemas whose required fields already demand real data (news items, table rows, a
# release headline) need no key fields.
KEY_FIELDS: dict[str, tuple[str, ...]] = {
    "earnings": ("revenue", "diluted_eps"),
    "product": ("price",),
}
