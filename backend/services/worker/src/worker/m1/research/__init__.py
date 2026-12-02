"""Module Research Lần 2 (M1): bổ sung dữ kiện web & trang phụ, ưu tiên dữ liệu cào trực tiếp."""

from worker.m1.research.service import (
    RESEARCH_PAGE_TYPES,
    ResearchDocument,
    ResearchError,
    ResearchResult,
    analyze_pkb_gaps,
    is_research_source,
    merge_direct_priority,
    research_enrich_pkb,
    tavily_configured,
)

__all__ = [
    "RESEARCH_PAGE_TYPES",
    "ResearchDocument",
    "ResearchError",
    "ResearchResult",
    "analyze_pkb_gaps",
    "is_research_source",
    "merge_direct_priority",
    "research_enrich_pkb",
    "tavily_configured",
]
