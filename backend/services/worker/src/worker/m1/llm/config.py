"""Cấu hình lớp gọi LLM (ADR-0002). Đè bằng biến môi trường `LLM_<TÊN_HOA>`.

Ví dụ `LLM_PROVIDER=fixture`, `LLM_RETRY_DELAYS_S=5,10,20`.

`GEMINI_API_KEY` giữ tên chuẩn của Google, không có tiền tố.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel

ENV_PREFIX = "LLM_"

# Giá niêm yết USD / 1M token (gói trả phí, Standard), tra tại
# https://ai.google.dev/gemini-api/docs/pricing. Giá output đã gồm thinking token.
# Free tier vẫn ghi giá niêm yết (quy ước #74): cost_usd là số quy đổi, không phải tiền đã trả.
PRICES_CHECKED_AT = "2026-11-28"
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-4-hydrogen": (1.50, 7.50),
}


class LLMSettings(BaseModel):
    # gemini: gọi API thật. freemodel: OpenAI-compatible endpoint. fixture: không gọi mạng.
    provider: Literal["gemini", "freemodel", "fixture"] = "gemini"
    model: str = "gemini-3.5-flash-lite"
    fallback_models: tuple[str, ...] = ()
    temperature: float = 0.0
    # Chặn trên output mỗi lời gọi, gồm cả thinking token (spike, mode batch).
    max_output_tokens: int = 16384
    timeout_s: float = 180.0
    # Chờ trước mỗi lần gọi lại khi 429 RPM / 500 / 503 (#70). Hết danh sách thì bỏ cuộc.
    retry_delays_s: tuple[float, ...] = (5, 10, 20, 40, 60)
    fixture_path: str = ""  # file JSON cho provider fixture (xem llm/fixture.py)
    api_key: str = ""  # GEMINI_API_KEY hoặc FREEMODEL_API_KEY theo provider
    base_url: str = "https://freemodel.in/v1"
    input_price_per_1m: float = 0.0
    output_price_per_1m: float = 0.0

    @property
    def prices(self) -> tuple[float, float]:
        """(giá input, giá output) USD / 1M token của model đang dùng."""
        if self.provider == "freemodel":
            return self.input_price_per_1m, self.output_price_per_1m
        if self.model not in MODEL_PRICES:
            raise ValueError(f"chưa có giá cho model {self.model!r}: thêm vào MODEL_PRICES")
        return MODEL_PRICES[self.model]

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None, *, role: str | None = None
    ) -> LLMSettings:
        env = os.environ if env is None else env
        role_prefix = f"{ENV_PREFIX}{role.strip().upper()}_" if role and role.strip() else ""

        def _get(suffix: str) -> str | None:
            if role_prefix:
                scoped = env.get(role_prefix + suffix)
                if scoped is not None and scoped.strip() != "":
                    return scoped
            return env.get(ENV_PREFIX + suffix)

        provider = (_get("PROVIDER") or "gemini").strip().lower() or "gemini"
        resolved_base_url = (_get("BASE_URL") or cls.model_fields["base_url"].default or "").strip()
        scoped_api_key = (env.get(role_prefix + "API_KEY", "") if role_prefix else "").strip()
        if scoped_api_key:
            api_key = scoped_api_key
        elif provider == "freemodel":
            if "deepseek.com" in resolved_base_url.lower():
                api_key = (
                    env.get("DEEPSEEK_API_KEY", "").strip()
                    or env.get("LLM_API_KEY", "").strip()
                    or env.get("FREEMODEL_API_KEY", "").strip()
                )
            else:
                api_key = (
                    env.get("LLM_API_KEY", "").strip() or env.get("FREEMODEL_API_KEY", "").strip()
                )
        else:
            api_key = env.get("GEMINI_API_KEY", "").strip() or env.get("LLM_API_KEY", "").strip()

        values: dict[str, Any] = {
            "provider": provider,
            "api_key": api_key,
        }
        if provider == "freemodel" and not _get("MODEL"):
            values["model"] = "gpt-6.1-sol"
        for name, field in cls.model_fields.items():
            if name in {"api_key", "provider"}:
                continue
            raw = _get(name.upper())
            if raw is None:
                continue
            if field.annotation in (tuple[float, ...], tuple[str, ...]):
                # Nhận "5,10,20" hoặc JSON "[5, 10, 20]"
                values[name] = (
                    json.loads(raw)
                    if raw.lstrip().startswith("[")
                    else [v.strip() for v in raw.split(",") if v.strip()]
                )
            else:
                values[name] = raw
        return cls(**values)
