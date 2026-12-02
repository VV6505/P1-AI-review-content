"""Giới hạn số từ và ký tự chuẩn theo từng slot giao diện (9:16 & 16:9).

Đảm bảo lớp kiểm soát kép chống tràn/cắt chữ:
1. Tầng Prompt & JSON Schema: nhúng luật độ dài cứng cho LLM.
2. Tầng Hậu xử lý (Post-parse): cắt gọn thông minh không làm gãy từ hoặc để từ treo cuối câu.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SlotBudget:
    max_words: int
    max_chars: int


# Tỉ lệ dọc 9:16 hẹp ngang hơn nhiều so với 16:9 nên khóa chặt hơn.
SLOT_BUDGETS_9X16: dict[str, SlotBudget] = {
    "kicker": SlotBudget(max_words=3, max_chars=20),
    "badge": SlotBudget(max_words=3, max_chars=18),
    "headline": SlotBudget(max_words=4, max_chars=26),
    "title": SlotBudget(max_words=5, max_chars=32),
    "subtitle": SlotBudget(max_words=8, max_chars=52),
    "card_title": SlotBudget(max_words=4, max_chars=26),
    "card_body": SlotBudget(max_words=8, max_chars=52),
    "stat_value": SlotBudget(max_words=2, max_chars=12),
    "stat_label": SlotBudget(max_words=4, max_chars=24),
    "prompt_line": SlotBudget(max_words=7, max_chars=44),
    "cta": SlotBudget(max_words=5, max_chars=30),
    "word_punch": SlotBudget(max_words=2, max_chars=14),
}

SLOT_BUDGETS_16X9: dict[str, SlotBudget] = {
    "kicker": SlotBudget(max_words=4, max_chars=28),
    "badge": SlotBudget(max_words=4, max_chars=24),
    "headline": SlotBudget(max_words=6, max_chars=40),
    "title": SlotBudget(max_words=7, max_chars=48),
    "subtitle": SlotBudget(max_words=11, max_chars=70),
    "card_title": SlotBudget(max_words=5, max_chars=34),
    "card_body": SlotBudget(max_words=11, max_chars=68),
    "stat_value": SlotBudget(max_words=2, max_chars=14),
    "stat_label": SlotBudget(max_words=5, max_chars=30),
    "prompt_line": SlotBudget(max_words=10, max_chars=62),
    "cta": SlotBudget(max_words=6, max_chars=38),
    "word_punch": SlotBudget(max_words=2, max_chars=16),
}

_DANGLING_WORDS = frozenset(
    {
        "và",
        "với",
        "vào",
        "cho",
        "của",
        "bằng",
        "để",
        "khi",
        "trong",
        "tại",
        "theo",
        "hoặc",
        "các",
        "một",
        "những",
        "từ",
        "đến",
        "là",
        "ở",
        "and",
        "or",
        "with",
        "for",
        "of",
        "to",
        "in",
        "on",
        "the",
        "a",
    }
)


def get_slot_budget(slot_role: str, aspect_ratio: str = "9:16") -> SlotBudget:
    table = SLOT_BUDGETS_16X9 if aspect_ratio == "16:9" else SLOT_BUDGETS_9X16
    return table.get(slot_role, table["subtitle"])


def enforce_text_budget(
    text: str,
    slot_role: str = "headline",
    *,
    aspect_ratio: str = "9:16",
    max_words: int | None = None,
    max_chars: int | None = None,
    strip_trailing_punct: bool = True,
) -> str:
    """Rút gọn text khớp giới hạn từ & ký tự của slot, tránh đứt từ hoặc để từ treo."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return ""
    budget = get_slot_budget(slot_role, aspect_ratio)
    w_lim = max(1, max_words if max_words is not None else budget.max_words)
    c_lim = max(4, max_chars if max_chars is not None else budget.max_chars)

    words = cleaned.split(" ")[:w_lim]
    out: list[str] = []
    cur = 0
    for w in words:
        extra = len(w) + (1 if out else 0)
        if out and cur + extra > c_lim:
            break
        out.append(w)
        cur += extra

    if not out:
        res = cleaned[:c_lim].strip()
    else:
        while len(out) > 1 and out[-1].rstrip(".,;:!?-–—").lower() in _DANGLING_WORDS:
            out.pop()
        res = " ".join(out)

    if strip_trailing_punct:
        res = res.rstrip(" ,;:-–—")
    return res


def prompt_budget_rules(aspect_ratio: str = "9:16") -> str:
    """Chuỗi luật ngắn gọn nhúng trực tiếp vào prompt AI để khóa chặt số từ/ký tự."""
    b = SLOT_BUDGETS_16X9 if aspect_ratio == "16:9" else SLOT_BUDGETS_9X16
    hl, sub, bdg, stat, cta = (
        b["headline"],
        b["subtitle"],
        b["badge"],
        b["stat_label"],
        b["cta"],
    )
    return (
        f"GIỚI HẠN CHỮ BẮT BUỘC (khung {aspect_ratio} — chống cắt chữ):\n"
        f"- Tiêu đề lớn (headline): tối đa {hl.max_words} từ ({hl.max_chars} ký tự).\n"
        f"- Phụ đề / mô tả (subtitle): tối đa {sub.max_words} từ ({sub.max_chars} ký tự).\n"
        f"- Nhãn ngắn / badge / kicker: tối đa {bdg.max_words} từ ({bdg.max_chars} ký tự).\n"
        f"- Nhãn chỉ số (stat_label): tối đa {stat.max_words} từ ({stat.max_chars} ký tự).\n"
        f"- Kêu gọi hành động (CTA): tối đa {cta.max_words} từ ({cta.max_chars} ký tự).\n"
        "- Tuyệt đối KHÔNG viết câu dài quá giới hạn; ưu tiên cụm từ súc tích, trọn nghĩa."
    )


def apply_schema_max_lengths(
    schema: dict[str, Any],
    field_roles: dict[str, str],
    *,
    aspect_ratio: str = "9:16",
) -> dict[str, Any]:
    """Gắn `maxLength` vào các thuộc tính chuỗi trong JSON Schema (không làm hỏng schema gốc)."""
    props = schema.get("properties")
    if not isinstance(props, dict):
        return schema
    for field_name, role in field_roles.items():
        prop = props.get(field_name)
        if not isinstance(prop, dict):
            continue
        budget = get_slot_budget(role, aspect_ratio)
        if prop.get("type") == "string":
            prop["maxLength"] = budget.max_chars
        elif prop.get("type") == "array" and isinstance(prop.get("items"), dict):
            if prop["items"].get("type") == "string":
                prop["items"]["maxLength"] = budget.max_chars
    return schema
