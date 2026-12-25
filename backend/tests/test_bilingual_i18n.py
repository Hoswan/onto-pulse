"""Tests for bilingual (English / Chinese) backend i18n, CLI headers, and Wiki synthesis."""

from __future__ import annotations

import pytest

from ontopulse.cli.config import CliProfile, build_headers
from ontopulse.connectors.errors import classify_http_response, detect_json_business_error
from ontopulse.core.i18n import current_lang, normalize_lang, request_lang, tr
from ontopulse.mining.knowledge import _field_note, _render_wiki_markdown
from ontopulse.models.enums import DocOrigin


def test_normalize_lang_and_contextvar() -> None:
    assert normalize_lang("en-US,en;q=0.9") == "en"
    assert normalize_lang("en") == "en"
    assert normalize_lang("zh-CN,zh;q=0.9") == "zh"
    assert normalize_lang("fr-FR", default="zh") == "zh"
    assert normalize_lang(None, default="en") == "en"

    tok = request_lang.set("en")
    try:
        assert current_lang() == "en"
        assert tr("中文", "English") == "English"
        assert tr("中文", "English", lang="zh") == "中文"
    finally:
        request_lang.reset(tok)

    assert current_lang() == "zh"
    assert tr("中文", "English") == "中文"


def test_connector_errors_respect_request_lang() -> None:
    tok_en = request_lang.set("en")
    try:
        err_504 = classify_http_response(504, "Gateway Timeout", "http://example/logs")
        assert "timeout" in err_504.error.lower()
        assert "HTTP 504" in err_504.error
        assert "narrow" in err_504.suggestion.lower()

        biz_err = detect_json_business_error(
            {"ok": False, "code": "QUERY_TIMEOUT", "message": "slow query 10000ms"}
        )
        assert biz_err is not None
        assert "timeout" in biz_err.error.lower() or "timed out" in biz_err.error.lower()
    finally:
        request_lang.reset(tok_en)

    tok_zh = request_lang.set("zh")
    try:
        err_504_zh = classify_http_response(504, "Gateway Timeout", "http://example/logs")
        assert "超时" in err_504_zh.error
    finally:
        request_lang.reset(tok_zh)


def test_cli_build_headers_accept_language() -> None:
    prof_en = CliProfile(server_url="http://localhost:8000", workspace="demo", language="en")
    headers_en = build_headers(prof_en)
    assert headers_en["Accept-Language"] == "en"

    prof_zh = CliProfile(server_url="http://localhost:8000", workspace="demo", language="zh")
    headers_zh = build_headers(prof_zh)
    assert headers_zh["Accept-Language"] == "zh"

    prof_default = CliProfile(server_url="http://localhost:8000", workspace="demo")
    headers_default = build_headers(prof_default)
    assert "Accept-Language" not in headers_default


def test_wiki_markdown_synthesis_bilingual() -> None:
    md_en = _render_wiki_markdown(
        target_kind="object",
        name="ServiceApp",
        display_name="Service Application",
        description="Production microservice metadata.",
        origin=DocOrigin.SYNTHESIZED,
        details_lines=["- Primary Key: `app_id`"],
        doc_excerpts=[],
        usage_commands=["ontopulse query object ServiceApp --limit 10"],
        anchors=["duckdb://cmdb/service_apps"],
        lang="en",
    )
    assert "Business Object Wiki" in md_en
    assert "\n\nProduction microservice metadata.\n" in md_en
    assert "## Fields" in md_en and "## Sources" in md_en
    assert "Auto-synthesized" not in md_en and "## Document excerpts" not in md_en

    md_zh = _render_wiki_markdown(
        target_kind="object",
        name="ServiceApp",
        display_name="业务应用",
        description="生产微服务元数据。",
        origin=DocOrigin.SYNTHESIZED,
        details_lines=["- 业务主键：`app_id`"],
        doc_excerpts=[],
        usage_commands=["ontopulse query object ServiceApp --limit 10"],
        anchors=["duckdb://cmdb/service_apps"],
        lang="zh",
    )
    assert "业务对象说明" in md_zh
    assert "\n\n生产微服务元数据。\n" in md_zh
    assert "## 字段" in md_zh and "## 依据" in md_zh
    assert "自动生成" not in md_zh and "## 文档摘录" not in md_zh
    for page in (md_en, md_zh):
        assert "ontopulse query object ServiceApp --limit 10" in page
        assert "duckdb://cmdb/service_apps" in page


def test_wiki_leads_with_source_material_without_repeating_the_excerpt() -> None:
    rule = "按故障发生时的值班表确认负责人。"
    md = _render_wiki_markdown(
        target_kind="relation",
        name="onCall",
        display_name="当班负责人",
        description=rule,
        origin=DocOrigin.EXTRACTED,
        details_lines=["- `Incident` → `Engineer`"],
        doc_excerpts=[
            ("值班 > 交接", "rota.md#handover", rule),
            ("应急 > 分工", "incident.md#duties", rule),
        ],
        usage_commands=[],
        anchors=["rota.md#handover", "shift.sql#L7"],
    )
    assert md.count(rule) == md.count("rota.md#handover") == 1
    assert md.count("incident.md#duties") == 1
    assert md.index(rule) < md.index("rota.md#handover") < md.index("## 关联条件")
    assert "shift.sql#L7" in md and "## CLI" not in md


def test_wiki_distinguishes_observed_values_from_enums_and_skips_sensitive_values() -> None:
    assert "Observed values" in _field_note({}, is_pii=False, lang="en", samples=["OPEN"])
    assert "枚举" in _field_note({"OPEN": {}}, is_pii=False, lang="zh")
    assert _field_note(["private"], is_pii=True, lang="zh", samples=["private"]) == " · PII"


@pytest.mark.asyncio
async def test_api_middleware_sets_request_lang_from_header() -> None:
    import httpx
    from fastapi import FastAPI

    from ontopulse.core.auth import OptionalAdminTokenMiddleware

    mini_app = FastAPI()
    mini_app.add_middleware(OptionalAdminTokenMiddleware)

    @mini_app.get("/api/v1/echo-lang")
    async def _echo_lang() -> dict[str, str]:
        return {"lang": current_lang()}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mini_app),
        base_url="http://testserver",
    ) as client:
        res_en = await client.get("/api/v1/echo-lang", headers={"Accept-Language": "en-US,en;q=0.9"})
        assert res_en.status_code == 200
        assert res_en.json()["lang"] == "en"

        res_zh = await client.get("/api/v1/echo-lang", headers={"Accept-Language": "zh-CN"})
        assert res_zh.status_code == 200
        assert res_zh.json()["lang"] == "zh"
