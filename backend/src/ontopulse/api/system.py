"""System settings & live LLM configuration/testing endpoints."""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from ontopulse.core.llm import (
    get_effective_llm_config,
    get_llm_client,
    set_runtime_llm_config,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])


class LlmConfigUpdate(BaseModel):
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    embedding_model: str | None = None


@router.get("/llm")
async def get_llm_settings() -> dict[str, Any]:
    return get_effective_llm_config(redact_key=True)


@router.put("/llm")
async def update_llm_settings(body: LlmConfigUpdate) -> dict[str, Any]:
    return set_runtime_llm_config(
        llm_base_url=body.llm_base_url,
        llm_api_key=body.llm_api_key,
        llm_model=body.llm_model,
        embedding_model=body.embedding_model,
    )


@router.post("/llm/test")
async def test_llm_settings() -> dict[str, Any]:
    ok, message = await get_llm_client().test_connection()
    return {"ok": ok, "message": message}
