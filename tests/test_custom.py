import pytest
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from schema_extractor import extractor, server
from schema_extractor.custom import (
    MAX_FIELDS,
    CustomField,
    CustomSchemaError,
    build_model,
    fields_signature,
    normalize_name,
    parse_fields,
)


def test_build_model_types_names_and_required_fields():
    model = build_model([
        {"name": "Title", "type": "text", "required": True, "description": "Main heading"},
        {"name": "price", "type": "float"},
        {"name": "Release Date"},
        {"name": "tags", "type": "list of text"},
        {"name": "in_stock", "type": "boolean"},
        {"name": "", "type": "text"},  # a blank editor row is ignored
    ])
    assert list(model.model_fields) == ["title", "price", "release_date", "tags", "in_stock"]
    assert model.model_fields["title"].is_required()
    assert not model.model_fields["price"].is_required()
    assert model.model_fields["title"].description == "Main heading"
    assert model(title="X", price="1.5", tags=["a"]).price == 1.5
    with pytest.raises(ValidationError):
        model(title="")  # required text must not be empty
    with pytest.raises(ValidationError):
        model(price=1)  # title missing


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ([], "Add at least one field"),
        ([{"name": "   "}], "Add at least one field"),
        ([{"name": "9lives"}], "starts with a letter"),
        ([{"name": "!!!"}], "needs a name with Latin letters"),
        ([{"name": "price"}, {"name": "Price"}], "Two fields are named 'price'"),
        ([{"name": "model_dump"}], "reserved by Pydantic"),
        ([{"name": "copy"}], "reserved by Pydantic"),
        ([{"name": "x", "type": "datetime"}], "Unknown type 'datetime'"),
        ([{"name": "x" * 41}], "longer than 40 characters"),
        ([{"name": "x", "description": "d" * 201}], "longer than 200 characters"),
        ([{"name": f"f{i}"} for i in range(MAX_FIELDS + 1)], f"at most {MAX_FIELDS} fields"),
    ],
)
def test_parse_fields_rejects_bad_field_lists(fields, message):
    with pytest.raises(CustomSchemaError, match=message):
        parse_fields(fields)


def test_names_normalise_and_signature_tracks_changes():
    assert normalize_name("  Release Date (UTC) ") == "release_date_utc"
    a = fields_signature([{"name": "price", "type": "number"}])
    assert a == fields_signature([CustomField(name="Price", type="number")])
    assert a != fields_signature([{"name": "price", "type": "number", "required": True}])
    assert fields_signature([]).startswith("invalid:")


def _fake_model(answers):
    answers = iter(answers)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args=next(answers))])

    return FunctionModel(respond)


@pytest.fixture
def offline(monkeypatch):
    async def fake_page(url: str) -> str:
        return "Fixture page"

    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(extractor, "fetch_page", fake_page)

    def use(answers):
        monkeypatch.setattr(extractor, "get_model", lambda backend: _fake_model(answers))
    return use


@pytest.mark.asyncio
async def test_custom_schema_runs_through_validation_and_self_repair(offline):
    model = build_model([{"name": "title", "required": True}, {"name": "price", "type": "number"}])
    offline([{"title": "", "price": 3}, {"title": "Widget", "price": 3}])

    run = await extractor.extract_with_stats("https://example.com", schema=model, backend="test")

    assert run.output.title == "Widget"
    assert run.stats.retries == 1  # the empty required title was sent back to the model
    assert run.stats.model_calls[1].retry_reason.startswith("Failed validation, title")


@pytest.mark.asyncio
async def test_mcp_extract_custom_returns_the_fields(offline):
    offline([{"name_of_product": "Bulbasaur", "price": 63.0}])
    result = await server.extract_custom(
        "https://example.com",
        [CustomField(name="name of product", required=True), CustomField(name="price", type="number")],
    )
    assert result == {"name_of_product": "Bulbasaur", "price": 63.0}


@pytest.mark.asyncio
async def test_mcp_extract_custom_reports_bad_fields_as_tool_errors(offline):
    with pytest.raises(ToolError, match="Two fields are named 'price'"):
        await server.extract_custom("https://example.com",
                                    [CustomField(name="price"), CustomField(name="Price")])


def test_required_fields_reject_blank_text_and_blank_list_items():
    model = build_model([{"name": "title", "required": True},
                         {"name": "tags", "type": "list of text", "required": True},
                         {"name": "price", "type": "number"}])
    for blank in ({"title": "  ", "tags": ["x"]}, {"title": "x", "tags": [" "]},
                  {"title": "x", "tags": []}):
        with pytest.raises(ValidationError):
            model.model_validate({**blank, "price": 3})
    assert model.model_validate({"title": " Hi ", "tags": ["a"]}).title == "Hi"


def test_model_prefixed_names_are_allowed_but_pydantic_attributes_are_not():
    model = build_model([{"name": "Model number"}, {"name": "model year"}])
    assert list(model.model_fields) == ["model_number", "model_year"]
    with pytest.raises(CustomSchemaError, match="reserved"):
        parse_fields([{"name": "model_dump"}])


def test_accents_are_folded_instead_of_dropped():
    names = [{"name": n} for n in ("Café", "Größe", "Łódź price", "Smørrebrød", "Œuvre")]
    assert [f.name for f in parse_fields(names)] == [
        "cafe", "grosse", "lodz_price", "smorrebrod", "oeuvre"]
    with pytest.raises(CustomSchemaError, match="Latin letters"):
        parse_fields([{"name": "价格"}])


@pytest.mark.parametrize("raw, expected", [("false", False), ("no", False), ("0", False),
                                           ("true", True), (1, True), (None, False)])
def test_required_strings_are_read_as_booleans(raw, expected):
    assert parse_fields([{"name": "flag", "required": raw}])[0].required is expected


def test_a_built_in_class_keeps_its_key_fields():
    from schema_extractor.extractor import _resolve_schema
    from schema_extractor.schemas import SCHEMAS

    assert _resolve_schema(SCHEMAS["earnings"]) == ("earnings", SCHEMAS["earnings"])


def test_number_fields_reject_infinity_and_nan():
    model = build_model([{"name": "price", "type": "number"}])
    assert model(price=51.77).price == 51.77
    for junk in ("inf", "-inf", "nan"):
        with pytest.raises(ValidationError):
            model(price=float(junk))
