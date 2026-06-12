"""Research profile loading.

A profile is a YAML file that fully describes a research area: the expert
persona handed to the LLM, the keywords used for local pre-filtering, the
search queries sent to the academic APIs, and the scoring guidance. Swapping
profiles is all it takes to repurpose the tracker for a different field.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import yaml


@dataclass
class Profile:
    name: str
    language: str  # "zh" or "en"
    topic_description: str
    expert_persona: str
    analysis_guidance: str
    custom_focus: str
    scoring_guidance: str
    arxiv_categories: str
    keywords: List[str] = field(default_factory=list)
    search_queries: List[str] = field(default_factory=list)


def load_profile(path: str) -> Profile:
    profile_path = Path(path)
    if not profile_path.exists():
        raise FileNotFoundError(
            f"Profile file not found: {profile_path}. "
            f"Set the PROFILE env var or --profile to a valid YAML profile."
        )

    with profile_path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    keywords = [str(k).strip().lower() for k in data.get("keywords", []) if str(k).strip()]
    queries = [str(q).strip() for q in data.get("search_queries", []) if str(q).strip()]

    language = str(data.get("language", "en")).strip().lower()
    if language not in ("zh", "en"):
        language = "en"

    return Profile(
        name=str(data.get("name", "Paper Tracker")).strip(),
        language=language,
        topic_description=str(data.get("topic_description", "")).strip(),
        expert_persona=str(data.get("expert_persona", "You are a research assistant.")).strip(),
        analysis_guidance=str(data.get("analysis_guidance", "")).strip(),
        custom_focus=str(data.get("custom_focus", "")).strip(),
        scoring_guidance=str(data.get("scoring_guidance", "")).strip(),
        arxiv_categories=str(data.get("arxiv_categories", "cat:cs.LG")).strip(),
        keywords=keywords,
        search_queries=queries,
    )
