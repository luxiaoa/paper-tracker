"""Render the email digest and the optional markdown watch-list export.

Email labels are localized: pass ``language="zh"`` or ``language="en"`` to
:func:`build_email_html`. The language of the LLM-generated *content* is
controlled separately by the profile; this only controls the template labels.
"""

import html
import json
import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

from .models import Paper, PaperAnalysis
from .profile import Profile


# ============================================================
# Localized labels
# ============================================================

LABELS = {
    "en": {
        "subject_suffix": "latest papers",
        "topic": "Topic",
        "source_used": "Source used",
        "run_summary": "Run Summary",
        "new_processed": "New processed papers",
        "already": "Already processed papers",
        "selected": "Selected papers",
        "watchlist_candidates": "Watch-list candidates",
        "skipped_local": "Skipped (local keyword)",
        "skipped_llm": "Skipped (LLM)",
        "llm_failures": "LLM failures",
        "selected_papers": "Selected Papers",
        "none_selected": "No papers reached the push threshold in this run.",
        "priority_suffix": "Priority",
        "watch_list": "Watch List",
        "watch_desc": "These did not reach the push threshold but fall in the "
                      "watch-list score range — worth a manual look / keyword tuning.",
        "source": "Source",
        "authors": "Authors",
        "published": "Published",
        "url": "URL",
        "pdf": "PDF",
        "relevance": "Relevance",
        "priority": "Priority",
        "topic_field": "Topic",
        "summary": "Summary",
        "key_methods": "Key methods",
        "domain_relevance": "Relevance to your focus",
        "performance": "Performance",
        "perf_summary": "Summary",
        "metrics": "Metrics",
        "datasets": "Datasets / conditions",
        "baselines": "Baselines",
        "limitations": "Limitations",
        "suggested": "Suggested directions",
        "reason": "Reason",
        "na": "N/A",
        "priority_high": "HIGH",
        "priority_medium": "MEDIUM",
        "priority_low": "LOW",
        "priority_skip": "SKIP",
    },
    "zh": {
        "subject_suffix": "最新论文",
        "topic": "主题",
        "source_used": "使用数据源",
        "run_summary": "运行概要",
        "new_processed": "本次新处理论文",
        "already": "已处理过的论文",
        "selected": "入选论文",
        "watchlist_candidates": "观察列表候选",
        "skipped_local": "本地关键词过滤跳过",
        "skipped_llm": "大模型判定跳过",
        "llm_failures": "大模型调用失败",
        "selected_papers": "入选论文",
        "none_selected": "本次没有达到推送阈值的论文。",
        "priority_suffix": "优先级",
        "watch_list": "观察列表",
        "watch_desc": "以下论文未达到推送阈值，但处于观察分数区间，建议人工查看或调整关键词。",
        "source": "来源",
        "authors": "作者",
        "published": "发表时间",
        "url": "链接",
        "pdf": "PDF",
        "relevance": "相关度",
        "priority": "优先级",
        "topic_field": "主题",
        "summary": "主要内容",
        "key_methods": "关键方法",
        "domain_relevance": "与你研究方向的相关性",
        "performance": "性能情况",
        "perf_summary": "性能总结",
        "metrics": "性能指标",
        "datasets": "数据集 / 测试条件",
        "baselines": "对比基线",
        "limitations": "局限性",
        "suggested": "建议方向",
        "reason": "推送理由",
        "na": "无",
        "priority_high": "高",
        "priority_medium": "中",
        "priority_low": "低",
        "priority_skip": "跳过",
    },
}


def normalize_language(language: str) -> str:
    lang = (language or "en").strip().lower()
    return lang if lang in LABELS else "en"


def esc(value: object) -> str:
    return html.escape(str(value or ""))


def priority_rank(priority: str) -> int:
    return {"high": 0, "medium": 1, "low": 2, "skip": 3, "local_skip": 4}.get(priority, 9)


def _join(values: List[str], na: str) -> str:
    return ", ".join(values) if values else na


def _priority_word(label: dict, priority: str) -> str:
    return label.get(f"priority_{priority}", priority.upper())


def email_subject(profile: Profile, language: str) -> str:
    label = LABELS[normalize_language(language)]
    today = datetime.now().strftime("%Y-%m-%d")
    return f"[{profile.name}] {today} {label['subject_suffix']}"


def render_paper_block(idx: int, paper: Paper, analysis: PaperAnalysis, label: dict) -> str:
    na = label["na"]
    experiments = "".join(f"<li>{esc(x)}</li>" for x in analysis.suggested_directions)
    return f"""
    <hr>
    <h3>{idx}. {esc(paper.title)}</h3>
    <p><b>{label['source']}:</b> {esc(paper.source)}</p>
    <p><b>{label['authors']}:</b> {esc(", ".join(paper.authors))}</p>
    <p><b>{label['published']}:</b> {esc(paper.published)}</p>
    <p><b>{label['url']}:</b> <a href="{esc(paper.url)}">{esc(paper.url)}</a></p>
    <p><b>{label['pdf']}:</b> <a href="{esc(paper.pdf_url)}">{esc(paper.pdf_url)}</a></p>

    <p><b>{label['relevance']}:</b> {analysis.relevance_score}/100 &nbsp; <b>{label['priority']}:</b> {esc(_priority_word(label, analysis.priority))}</p>
    <p><b>{label['topic_field']}:</b> {esc(analysis.topic)}</p>
    <p><b>{label['summary']}:</b> {esc(analysis.summary)}</p>
    <p><b>{label['key_methods']}:</b> {esc(_join(analysis.key_methods, na))}</p>
    <p><b>{label['domain_relevance']}:</b> {esc(analysis.domain_relevance)}</p>

    <h4>{label['performance']}</h4>
    <p><b>{label['perf_summary']}:</b> {esc(analysis.performance_summary)}</p>
    <p><b>{label['metrics']}:</b> {esc(_join(analysis.performance_metrics, na))}</p>
    <p><b>{label['datasets']}:</b> {esc(_join(analysis.benchmark_datasets, na))}</p>
    <p><b>{label['baselines']}:</b> {esc(_join(analysis.baseline_methods, na))}</p>
    <p><b>{label['limitations']}:</b> {esc(analysis.limitations)}</p>

    <p><b>{label['suggested']}:</b></p>
    <ul>{experiments}</ul>
    <p><b>{label['reason']}:</b> {esc(analysis.reason)}</p>
    """


def build_email_html(
    profile: Profile,
    selected: List[Tuple[Paper, PaperAnalysis]],
    watchlist: List[Tuple[Paper, PaperAnalysis]],
    source_used: str,
    stats: dict,
    watch_min: int,
    watch_max: int,
    language: str = "en",
) -> str:
    label = LABELS[normalize_language(language)]
    today = datetime.now().strftime("%Y-%m-%d")

    selected_sorted = sorted(
        selected,
        key=lambda item: (priority_rank(item[1].priority), -item[1].relevance_score),
    )
    selected_ids = {paper.paper_id for paper, _ in selected_sorted}
    watch_only = sorted(
        [(p, a) for p, a in watchlist if p.paper_id not in selected_ids],
        key=lambda item: item[1].relevance_score,
        reverse=True,
    )

    parts = [
        f"<h2>{esc(profile.name)} - {today}</h2>",
        f"<p><b>{label['topic']}:</b> {esc(profile.topic_description)}</p>",
        f"<p><b>{label['source_used']}:</b> {esc(source_used)}</p>",
        f"<h3>{label['run_summary']}</h3>",
        "<ul>",
        f"<li>{label['new_processed']}: {stats['processed']}</li>",
        f"<li>{label['already']}: {stats['already']}</li>",
        f"<li>{label['selected']}: {len(selected_sorted)}</li>",
        f"<li>{label['watchlist_candidates']} ({watch_min}-{watch_max}): {len(watchlist)}</li>",
        f"<li>{label['skipped_local']}: {stats['local_skip']}</li>",
        f"<li>{label['skipped_llm']}: {stats['llm_skip']}</li>",
        f"<li>{label['llm_failures']}: {stats['llm_failed']}</li>",
        "</ul>",
    ]

    if selected_sorted:
        current_priority = None
        for idx, (paper, analysis) in enumerate(selected_sorted, start=1):
            if analysis.priority != current_priority:
                current_priority = analysis.priority
                parts.append(f"<h2>{esc(_priority_word(label, current_priority))} {label['priority_suffix']}</h2>")
            parts.append(render_paper_block(idx, paper, analysis, label))
    else:
        parts.append(f"<h2>{label['selected_papers']}</h2>")
        parts.append(f"<p>{label['none_selected']}</p>")

    if watch_only:
        parts.append(f"<h2>{label['watch_list']} ({watch_min}-{watch_max})</h2>")
        parts.append(f"<p>{label['watch_desc']}</p>")
        for idx, (paper, analysis) in enumerate(watch_only, start=1):
            parts.append(render_paper_block(idx, paper, analysis, label))

    return "\n".join(parts)


def export_watchlist_md(db_path: str, min_score: int, max_score: int) -> None:
    """Dump watch-list candidates to a markdown file under data/ for manual review."""
    if not os.path.exists(db_path):
        return

    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        """
        SELECT paper_id, source, title, url, published, relevance_score, priority, analysis_json
        FROM papers
        WHERE relevance_score BETWEEN ? AND ?
        ORDER BY relevance_score DESC
        """,
        (min_score, max_score),
    ).fetchall()
    conn.close()

    today = datetime.now().strftime("%Y-%m-%d")
    out_dir = Path("data")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"watchlist_{min_score}_{max_score}_{today}.md"

    na = "N/A"
    lines = [f"# Watch-list candidates {min_score}-{max_score} - {today}\n", f"Total: {len(rows)}\n"]
    for idx, row in enumerate(rows, start=1):
        paper_id, source, title, url, published, score, priority, analysis_json = row
        lines += ["\n---\n", f"## {idx}. {title}\n",
                  f"- Paper ID: {paper_id}", f"- Score: {score}", f"- Priority: {priority}",
                  f"- Source: {source}", f"- Published: {published}", f"- URL: {url}"]
        if analysis_json:
            try:
                a = json.loads(analysis_json)
                lines += ["\n### Summary", a.get("summary", ""),
                          "\n### Key methods", _join(a.get("key_methods", []), na),
                          "\n### Relevance to focus", a.get("domain_relevance", ""),
                          "\n### Performance", a.get("performance_summary", ""),
                          "\n### Metrics", _join(a.get("performance_metrics", []), na),
                          "\n### Datasets", _join(a.get("benchmark_datasets", []), na),
                          "\n### Baselines", _join(a.get("baseline_methods", []), na),
                          "\n### Limitations", a.get("limitations", ""),
                          "\n### Reason", a.get("reason", "")]
            except Exception as e:
                lines.append(f"\nFailed to parse analysis_json: {e}")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    logging.info("Exported watch-list candidates to %s", out_path)
