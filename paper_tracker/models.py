"""Data models shared across the tracker."""

from typing import List, Literal

from pydantic import BaseModel, Field


class Paper(BaseModel):
    """A normalized paper record, identical across every source."""

    paper_id: str
    source: str
    title: str
    abstract: str
    authors: List[str]
    published: str
    updated: str
    url: str
    pdf_url: str
    categories: List[str]


class PaperAnalysis(BaseModel):
    """Structured judgement produced by the LLM for a single paper.

    Field *descriptions* are topic-neutral; the actual research focus is
    injected through the profile, and the language of the free-text fields is
    controlled by the profile's ``language`` setting.
    """

    is_relevant: bool = Field(
        description="Whether the paper is relevant to the configured research topic."
    )
    relevance_score: int = Field(description="Relevance score from 0 to 100.", ge=0, le=100)
    priority: Literal["high", "medium", "low", "skip"] = Field(description="Push priority.")
    topic: str = Field(description="Main topic of the paper.")
    summary: str = Field(description="Main contribution / summary of the paper.")
    key_methods: List[str] = Field(
        default_factory=list,
        description="Key methods, techniques, models or tools used in the paper.",
    )
    domain_relevance: str = Field(
        default="",
        description="How the paper relates to the user's specific research focus described in the profile.",
    )
    performance_summary: str = Field(
        default="",
        description=(
            "Performance / results reported by the paper. Mention concrete numbers "
            "(metrics, datasets, gains) when available, or explicitly state that no "
            "results are reported. Do not invent numbers."
        ),
    )
    performance_metrics: List[str] = Field(
        default_factory=list,
        description="Concrete metrics reported or discussed, e.g. accuracy, F1, BD-rate, PSNR, bitrate, runtime.",
    )
    benchmark_datasets: List[str] = Field(
        default_factory=list,
        description="Datasets, benchmarks or test conditions mentioned.",
    )
    baseline_methods: List[str] = Field(
        default_factory=list,
        description="Compared baselines / prior methods, or empty if none reported.",
    )
    limitations: str = Field(
        default="",
        description="Limitations of the evidence or method, e.g. only abstract available, no numeric results.",
    )
    suggested_directions: List[str] = Field(
        default_factory=list,
        description="Suggested follow-up experiments or research directions.",
    )
    reason: str = Field(description="Reason to push or skip this paper.")
