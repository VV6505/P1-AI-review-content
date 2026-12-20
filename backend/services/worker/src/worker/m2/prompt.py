"""System prompt lấy nguyên văn từ prompt của Định (khối ```text trong `contract/*.prompt.md`)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import cache
from typing import Any

from worker.language_utils import normalize_language, script_language_prompt_rule
from worker.m2.assets_match import format_asset_catalog_prompt
from worker.m2.validate import CONTRACT_DIR

PROMPT_FILE = "p1-ac-03-script-vi.prompt.md"
_BLOCK_RE = re.compile(r"```text\n(.*?)\n```", re.DOTALL)
_PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")
PLACEHOLDERS = (
    "product_id",
    "knowledge_version",
    "approved_pkb_json",
    "permitted_assets_json",
    "content_context_json",
)


@cache
def prompt_template() -> str:
    text = (CONTRACT_DIR / PROMPT_FILE).read_text(encoding="utf-8")
    blocks = _BLOCK_RE.findall(text)
    if len(blocks) != 1:
        raise ValueError(f"{PROMPT_FILE}: cần đúng 1 khối ```text, có {len(blocks)}")
    return blocks[0]


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)  # giữ tiếng Việt có dấu, không \uXXXX


def _conflict_paths(inp: dict[str, Any]) -> list[str]:
    pkb_data = (inp.get("approved_pkb") or {}).get("data") or {}
    conflicts = (pkb_data.get("quality") or {}).get("conflicts") or []
    paths: list[str] = []
    for item in conflicts:
        if not isinstance(item, dict):
            continue
        for key in ("field_path", "field", "path"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                paths.append(val.strip())
                break
    return list(dict.fromkeys(paths))


def build_system_prompt(
    inp: dict[str, Any],
    narration_range: tuple[int, int] | None = None,
    asset_catalog: Mapping[str, Mapping[str, Any]] | None = None,
    language: str = "vi",
) -> str:
    values = {
        "product_id": str(inp["product_id"]),
        "knowledge_version": str(inp["knowledge_version"]),
        "approved_pkb_json": _dump(inp["approved_pkb"]),
        "permitted_assets_json": _dump(inp["permitted_assets"]),
        "content_context_json": _dump(inp.get("content_context") or {}),
    }
    out = prompt_template()
    # Kiểm trên template (không kiểm trên kết quả: dữ liệu PKB có thể chứa "{{").
    found = set(_PLACEHOLDER_RE.findall(out))
    if found != set(PLACEHOLDERS):
        raise ValueError(f"placeholder trong prompt {sorted(found)} khác {list(PLACEHOLDERS)}")
    # Thay 1 lượt: dữ liệu đã điền không bị thay tiếp.
    rendered = _PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], out)
    conflicts = _conflict_paths(inp)
    if conflicts:
        joined = ", ".join(f"`{path}`" for path in conflicts)
        rendered += (
            f"\n\nCẢNH BÁO FACT XUNG ĐỘT (CẤM DÙNG): Các đường dẫn sau đang có xung đột "
            f"chưa được giải quyết trong PKB: {joined}. "
            "TUYỆT ĐỐI KHÔNG đưa bất kỳ đường dẫn nào khớp hoặc nằm bên dưới danh sách trên "
            "vào `fact_refs`, `hook.fact_refs`, `cta.fact_refs` hay `claims`. "
            "Hãy chỉ chọn các fact khác không xung đột trong `identity`, `features`, `usp`."
        )
    norm_lang = normalize_language(language)
    if narration_range is not None:
        low, high = narration_range
        rendered = rendered.replace("115–150", f"{low}–{high}").replace("150–170", f"{low}–{high}")
        rendered += (
            f"\n\nLƯU Ý ĐỘ DÀI BẮT BUỘC: Tổng số âm tiết toàn bộ `narration_segments` phải gọn "
            f"trong khoảng {low}–{high} âm tiết. Chia ngân sách lời đọc cho các cảnh trước khi "
            "viết; mỗi cảnh tập trung một ý có căn cứ, tránh lặp lại cùng lợi ích. "
            f"Không vượt {high} âm tiết và không thêm claim để kéo dài. "
            "Mở đầu nêu ngay điều người xem sẽ hiểu hoặc làm được; phần giữa giải thích "
            "cụ thể bằng fact trong PKB; kết thúc bằng CTA phù hợp content_context."
        )
    if asset_catalog:
        rendered += format_asset_catalog_prompt(asset_catalog)
    if norm_lang != "vi":
        rendered += "\n\n" + script_language_prompt_rule(norm_lang, for_m2_schema=True)
        if norm_lang == "zh":
            rendered += (
                "\n\nTARGET SPOKEN LENGTH (Chinese): Write roughly 185–240 Chinese characters "
                "across all `narration_segments` (about 45–55 seconds spoken across 5–6 scenes, "
                "2–3 concise sentences per scene). Do not write only one short sentence per scene."
            )
        else:
            lang_label = {"en": "English", "hi": "Hindi", "es": "Spanish"}.get(
                norm_lang, "target-language"
            )
            rendered += (
                f"\n\nTARGET SPOKEN LENGTH ({lang_label}): Write roughly 125–165 {lang_label} "
                "words across all `narration_segments` (about 45–55 seconds spoken across "
                "5–6 scenes, 2–3 natural sentences per scene) so every clip has breathing room."
            )
    requested_cta = (inp.get("content_context") or {}).get("cta")
    if isinstance(requested_cta, dict):
        req_text = requested_cta.get("text")
        if isinstance(req_text, str) and req_text.strip():
            quoted_cta = _dump(req_text)
            dest_rule = (
                f" và `cta.destination` bằng `{_dump(requested_cta.get('destination'))}`"
                if "destination" in requested_cta
                else ""
            )
            rendered += (
                "\n\nBẢO TOÀN CTA NGƯỜI DÙNG (BẮT BUỘC TUYỆT ĐỐI): "
                f"Phải sao chép nguyên văn từng ký tự chuỗi {quoted_cta} (kể cả dấu câu cuối, "
                "không dịch sang ngôn ngữ khác, không thêm/bớt ký tự hoặc đổi cách diễn đạt) vào "
                f"`cta.text`{dest_rule}, đồng thời đặt đúng nguyên văn chuỗi đó làm đoạn kết của "
                'cảnh cuối có `role: "cta"` trong `narration_segments`.'
            )
    return rendered


def build_user_prompt(inp: dict[str, Any]) -> str:
    return "Tạo kịch bản theo các quy tắc trong system prompt. Chỉ trả JSON."
