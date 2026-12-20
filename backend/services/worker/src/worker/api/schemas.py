"""Request/response của API P1. Hình dạng theo `docs/specs/p1-pipeline-db-contract.md`."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

IdempotencyKey = Field(min_length=1, max_length=200)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductCreate(Strict):
    website_url: str = Field(min_length=1, max_length=2048)
    name: str | None = Field(default=None, max_length=200)


class ProductOut(BaseModel):
    id: UUID
    website_url: str
    name: str | None = None
    status: str


class CrawlRequest(Strict):
    idempotency_key: str = IdempotencyKey
    n8n_execution_id: str | None = Field(default=None, min_length=1, max_length=100)
    # Hai vùng này chỉ là dữ liệu đầu vào. `owner_context` không trở thành fact nếu chưa được
    # đưa vào PKB với origin=owner và được duyệt; creative_preferences chỉ đi tới M2.
    owner_context: str | None = Field(default=None, max_length=4000)
    creative_preferences: str | None = Field(default=None, max_length=4000)
    # Chỉ dùng trong demo local. Đây là id phiên cookie Playwright, không phải tài khoản/mật khẩu.
    auth_session_id: UUID | None = None
    # Chế độ cào 2 lần: Lần 1 cào trực tiếp từ máy (ưu tiên) + Lần 2 AI Research bổ sung.
    enable_research: bool = False
    research_focus: str | None = Field(default=None, max_length=1000)
    research_urls: list[str] = Field(default_factory=list, max_length=5)


class LoginOpen(Strict):
    login_url: str = Field(min_length=1, max_length=2048)


class DiscoveryPreflightOut(BaseModel):
    requires_login: bool
    login_url: str | None = None
    reason: str | None = None


class LoginStatusOut(BaseModel):
    status: Literal["none", "browser_open", "closed", "timeout"]


class LoginFinishOut(BaseModel):
    authenticated: bool
    auth_session_id: UUID | None = None
    final_url: str | None = None


class TemplateRecommendationRequest(Strict):
    pkb_version: int = Field(gt=0)


class VideoRequest(Strict):
    pkb_version: int = Field(gt=0)
    script_revision: int = Field(gt=0)
    idempotency_key: str = IdempotencyKey
    render_profile: str | None = Field(default=None, min_length=1, max_length=100)
    n8n_execution_id: str | None = Field(default=None, min_length=1, max_length=100)
    # Tham số render (preset, tỉ lệ, template). Chưa chốt cách chia job, nên để tự do.
    options: dict[str, Any] = {}


class JobCreated(BaseModel):
    job_id: UUID


class JobPatch(Strict):
    """Worker/n8n cập nhật job. Chuyển trạng thái sai bị DB từ chối (409)."""

    status: Literal["queued", "running", "completed", "failed"] | None = None
    error: str | None = Field(default=None, max_length=2000)
    attempts: int | None = Field(default=None, ge=0)
    pkb_version: int | None = Field(default=None, gt=0)
    result_manifest: dict[str, Any] | None = None
    n8n_execution_id: str | None = Field(default=None, min_length=1, max_length=100)
    cost_breakdown: dict[str, Any] | None = None


class PkbCreate(Strict):
    data: dict[str, Any]
    sources: list[dict[str, Any]]


class PkbRevise(Strict):
    """Hai trường identity mà owner được sửa an toàn trong PKB v0.3."""

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)


class PkbResearchRequest(Strict):
    """Chạy lượt Research Lần 2 bổ sung cho PKB hiện có (luôn ưu tiên dữ liệu cào trực tiếp)."""

    research_focus: str | None = Field(default=None, max_length=1000)
    research_urls: list[str] = Field(default_factory=list, max_length=5)
    crawl_job_id: UUID | None = None


class PkbResearchOut(BaseModel):
    version: int
    report: dict[str, Any] = {}
    warnings: list[str] = []
    cost_breakdown: dict[str, Any] = {}


class VersionCreated(BaseModel):
    version: int


class ScriptCreate(Strict):
    knowledge_version: int = Field(gt=0)
    content: dict[str, Any]
    idempotency_key: str = IdempotencyKey
    parent_revision: int | None = Field(default=None, gt=0)
    report: dict[str, Any] = {}
    cost_breakdown: dict[str, Any] = {}


class QaFeedback(Strict):
    """Một góp ý QA cụ thể cho lượt sửa (vd. lỗi lời–hình). Chỉ người/QA gửi, không tự sinh."""

    message: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    scene_id: str | None = Field(default=None, max_length=50)
    segment_id: str | None = Field(default=None, max_length=50)
    path: str | None = Field(default=None, max_length=200)


class ScriptGenerate(Strict):
    """Yêu cầu sinh script từ PKB đã duyệt. Tư liệu (`permitted_assets`) do BE/n8n truyền vào."""

    knowledge_version: int = Field(gt=0)
    language: Literal["vi", "en", "zh", "hi", "es"] = "vi"
    idempotency_key: str = IdempotencyKey
    parent_revision: int | None = Field(default=None, gt=0)
    # Tư liệu có quyền dùng (asset_id, product_id, kind, allowed_use, rights_basis). Bảng assets
    # chưa có, nên tạm truyền trong request; M2 chỉ được trả về asset_id có trong danh sách này.
    permitted_assets: list[dict[str, Any]] = []
    # Tuỳ chọn: video_description, platform, intent, audience, approved/forbidden_claims, cta.
    content_context: dict[str, Any] | None = None
    # Góp ý QA cho lượt sinh này (kèm `parent_revision` khi sửa từ revision trước). Có góp ý thì
    # M2 dùng đúng một lượt sửa theo các góp ý đó.
    qa_feedback: list[QaFeedback] = Field(default=[], max_length=20)


class RevisionCreated(BaseModel):
    revision: int


class Review(Strict):
    decision: Literal["submit", "approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


class ReviewOut(BaseModel):
    status: str


class DesignSuggestRequest(Strict):
    template: str = Field(default="offset-shadow", min_length=1, max_length=60)
    crawl_job_id: UUID | None = None


class ModularScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    story_angle: Literal["launch", "pain-solution", "feature-deepdive", "proof-pricing"] = "launch"
    format_length: Literal["short", "standard", "full"] = "standard"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    exclude_fingerprints: list[str] = Field(default_factory=list, max_length=40)
    crawl_job_id: UUID | None = None


class KineticScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    story_angle: Literal["brand-impact", "pain-relief", "feature-punch", "proof-boost"] = (
        "brand-impact"
    )
    format_length: Literal["fast", "standard", "full"] = "standard"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    exclude_fingerprints: list[str] = Field(default_factory=list, max_length=40)
    crawl_job_id: UUID | None = None


class StompScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    story_angle: Literal["launch-punch", "pain-fix", "feature-stomp", "offer-proof"] = (
        "launch-punch"
    )
    format_length: Literal["teaser", "ads", "showcase"] = "ads"
    language: Literal["en", "vi"] = "en"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    exclude_fingerprints: list[str] = Field(default_factory=list, max_length=40)
    crawl_job_id: UUID | None = None


class SwissScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    story_angle: Literal[
        "product-showreel", "tech-deepdive", "problem-system", "launch-metrics"
    ] = "product-showreel"
    format_length: Literal["fast", "standard", "full"] = "standard"
    language: Literal["en", "vi"] = "en"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    exclude_fingerprints: list[str] = Field(default_factory=list, max_length=40)
    crawl_job_id: UUID | None = None


class ComposerScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    format_length: Literal["short", "standard", "full"] = "standard"
    aspect_ratio: Literal["9:16", "16:9"] = "9:16"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    crawl_job_id: UUID | None = None


class MusicMvScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    music_genre: Literal[
        "street-pop-rap", "lofi-chill-rap", "edm-hype", "acoustic-jingle", "kpop-bounce"
    ] = "street-pop-rap"
    custom_music_prompt: str | None = Field(default=None, max_length=200)
    format_length: Literal["short", "full"] = "short"
    language: Literal["bilingual", "en", "vi", "zh", "hi", "es"] = "bilingual"
    variation_seed: int = Field(default=1, ge=1, le=999)
    previous_summary: str | None = Field(default=None, max_length=600)
    crawl_job_id: UUID | None = None


class EditorialScriptRequest(Strict):
    pkb_version: int = Field(ge=1)
    aspect_ratio: Literal["9:16", "16:9"] = "9:16"
    format_length: Literal["short", "standard", "full"] = "standard"
    language: Literal["vi", "en"] = "vi"
    variation_seed: int = Field(default=1, ge=1, le=999)
    host_gender: Literal["auto", "female", "male"] = "auto"
    palette_preset: str = Field(default="auto", max_length=60)
    audio_mode: Literal["voiceover", "music-sfx"] = "voiceover"
    previous_summary: str | None = Field(default=None, max_length=600)
    crawl_job_id: UUID | None = None
