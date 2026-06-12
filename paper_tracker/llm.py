"""LLM analysis layer.

Two interchangeable backends judge each paper against the active profile:

* ``gemini``  – Google Gemini via the ``google-genai`` SDK.
* ``openai``  – any OpenAI-compatible Chat Completions endpoint. This covers the
  common domestic (China) providers, e.g.:
    - DeepSeek     base_url=https://api.deepseek.com/v1        model=deepseek-chat
    - Qwen/DashScope https://dashscope.aliyuncs.com/compatible-mode/v1  model=qwen-plus
    - Zhipu GLM    https://open.bigmodel.cn/api/paas/v4        model=glm-4-flash
    - Moonshot/Kimi https://api.moonshot.cn/v1                 model=moonshot-v1-8k
    - SiliconFlow  https://api.siliconflow.cn/v1               model=...
  ...as well as local Ollama (http://localhost:11434/v1).
"""

import json
import logging

import requests

from .config import Config
from .models import Paper, PaperAnalysis
from .profile import Profile


# ============================================================
# Prompt construction (profile-driven, topic-neutral code)
# ============================================================

def _language_instruction(language: str) -> str:
    if language == "zh":
        return "请用中文撰写所有自由文本字段（topic、summary 等）。"
    return "Write all free-text fields (topic, summary, etc.) in English."


def build_prompt(profile: Profile, paper: Paper, language: str = "") -> str:
    # `language` overrides the profile language (e.g. driven by EMAIL_LANGUAGE);
    # fall back to the profile's own language when not provided.
    language = (language or profile.language or "en").strip().lower()
    json_template = {
        "is_relevant": True,
        "relevance_score": 0,
        "priority": "high",
        "topic": "",
        "summary": "",
        "key_methods": [],
        "domain_relevance": "",
        "performance_summary": "",
        "performance_metrics": [],
        "benchmark_datasets": [],
        "baseline_methods": [],
        "limitations": "",
        "suggested_directions": [],
        "reason": "",
    }

    sections = [
        profile.expert_persona,
        "",
        f"Decide whether the following paper is worth pushing to a researcher working on: {profile.topic_description}.",
    ]
    if profile.analysis_guidance:
        sections += ["", profile.analysis_guidance]
    if profile.custom_focus:
        sections += [
            "",
            "When filling `domain_relevance`, specifically evaluate: " + profile.custom_focus,
        ]
    if profile.scoring_guidance:
        sections += ["", profile.scoring_guidance]

    sections += [
        "",
        _language_instruction(language),
        "",
        "Return ONLY a JSON object (no markdown, no extra text) with exactly these fields:",
        json.dumps(json_template, ensure_ascii=False, indent=2),
        "",
        "Paper:",
        f"Source: {paper.source}",
        f"Title: {paper.title}",
        f"Authors: {', '.join(paper.authors)}",
        f"Published: {paper.published}",
        f"Categories: {', '.join(paper.categories)}",
        f"URL: {paper.url}",
        f"Abstract: {paper.abstract}",
    ]
    return "\n".join(sections)


def extract_json_text(text: str) -> str:
    text = (text or "").strip()
    if text.startswith("```json"):
        text = text.removeprefix("```json").strip()
    if text.startswith("```"):
        text = text.removeprefix("```").strip()
    if text.endswith("```"):
        text = text.removesuffix("```").strip()

    try:
        json.loads(text)
        return text
    except Exception:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start:end + 1]
    return text


# ============================================================
# Backend: Gemini
# ============================================================

def _analyze_gemini(config: Config, prompt: str) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=config.gemini_api_key)
    try:
        response = client.models.generate_content(
            model=config.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=PaperAnalysis,
            ),
        )
    except TypeError:
        # Compatibility fallback for older google-genai versions.
        response = client.models.generate_content(
            model=config.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
    return response.text or ""


# ============================================================
# Backend: OpenAI-compatible (domestic APIs / DeepSeek / Qwen / GLM ...)
# ============================================================

def _analyze_openai_compatible(config: Config, prompt: str) -> str:
    base_url = config.openai_base_url.rstrip("/")
    url = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": config.openai_model,
        "messages": [
            {"role": "system", "content": "You are a precise research assistant that outputs only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }

    response = requests.post(url, headers=headers, json=payload, timeout=120)

    # Some compatible providers reject response_format; retry without it.
    if response.status_code >= 400 and "response_format" in (response.text or ""):
        logging.warning("Provider rejected response_format; retrying without JSON mode.")
        payload.pop("response_format", None)
        response = requests.post(url, headers=headers, json=payload, timeout=120)

    if response.status_code >= 400:
        raise RuntimeError(
            f"OpenAI-compatible request failed: HTTP {response.status_code}, {response.text[:500]}"
        )

    data = response.json()
    return data["choices"][0]["message"]["content"] or ""


# ============================================================
# Public entry
# ============================================================

def analyze_paper(config: Config, profile: Profile, paper: Paper, language: str = "") -> PaperAnalysis:
    prompt = build_prompt(profile, paper, language)

    if config.llm_backend == "gemini":
        raw_text = _analyze_gemini(config, prompt)
    elif config.llm_backend == "openai":
        raw_text = _analyze_openai_compatible(config, prompt)
    else:
        raise RuntimeError(f"Unsupported LLM_BACKEND={config.llm_backend!r}.")

    json_text = extract_json_text(raw_text)
    try:
        return PaperAnalysis.model_validate_json(json_text)
    except Exception:
        logging.error("LLM returned invalid schema for paper %s. Raw: %s", paper.paper_id, raw_text[:1000])
        raise


def should_push(analysis: PaperAnalysis, threshold: int) -> bool:
    if not analysis.is_relevant:
        return False
    if analysis.priority == "skip":
        return False
    if analysis.relevance_score < threshold:
        return False
    return True
