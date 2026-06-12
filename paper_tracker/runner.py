"""One end-to-end tracking pass: fetch -> filter -> analyze -> select -> email."""

import logging
import time
from typing import List, Tuple

from .config import Config
from .email_sender import send_email
from .llm import analyze_paper, should_push
from .models import Paper, PaperAnalysis
from .profile import Profile
from .report import build_email_html, email_subject, export_watchlist_md
from .sources import fetch_papers, local_keyword_hit
from .storage import already_processed, init_db, save_result


def run_once(config: Config, profile: Profile) -> None:
    init_db(config.db_path)

    logging.info("Profile: %s | topic: %s", profile.name, profile.topic_description)
    logging.info("LLM_BACKEND=%s | EMAIL_BACKEND=%s | PAPER_SOURCE=%s",
                 config.llm_backend, config.email_backend, config.paper_source)
    logging.info("MAX_RESULTS=%d SINCE_DAYS=%d PUSH_THRESHOLD=%d",
                 config.max_results, config.since_days, config.push_score_threshold)

    # Output language for BOTH the LLM analysis text and the email labels:
    # EMAIL_LANGUAGE if set, otherwise the profile's own language.
    output_language = config.email_language or profile.language
    logging.info("Output language: %s", output_language)

    source_used, papers = fetch_papers(config, profile)

    selected: List[Tuple[Paper, PaperAnalysis]] = []
    watchlist: List[Tuple[Paper, PaperAnalysis]] = []
    stats = {"processed": 0, "already": 0, "local_skip": 0, "llm_skip": 0, "llm_failed": 0}

    for paper in papers:
        if already_processed(config.db_path, paper.paper_id):
            stats["already"] += 1
            continue

        stats["processed"] += 1

        if not config.analyze_all_candidates and not local_keyword_hit(paper, profile):
            stats["local_skip"] += 1
            logging.info("Local keyword skip: %s | %s", paper.paper_id, paper.title)
            save_result(config.db_path, paper, analysis=None, pushed=False)
            continue

        logging.info("Analyzing: %s | %s", paper.paper_id, paper.title)
        try:
            analysis = analyze_paper(config, profile, paper, language=output_language)
        except Exception as e:
            stats["llm_failed"] += 1
            logging.exception("LLM analysis failed for %s: %s", paper.paper_id, e)
            # Don't persist failures, so they can be retried on the next run.
            continue

        if config.watchlist_min_score <= analysis.relevance_score <= config.watchlist_max_score:
            watchlist.append((paper, analysis))

        push = should_push(analysis, config.push_score_threshold)
        save_result(config.db_path, paper, analysis=analysis, pushed=push)

        if push:
            selected.append((paper, analysis))
            logging.info("Selected: score=%d priority=%s | %s",
                         analysis.relevance_score, analysis.priority, paper.title)
        else:
            stats["llm_skip"] += 1

        time.sleep(1.0)  # be gentle with the LLM API

    logging.info("Run summary: %s | selected=%d watchlist=%d", stats, len(selected), len(watchlist))

    export_watchlist_md(config.db_path, config.watchlist_min_score, config.watchlist_max_score)

    email_watchlist = watchlist if config.include_watchlist_in_email else []

    if selected or email_watchlist or config.send_empty_report:
        subject = email_subject(profile, output_language)
        html_body = build_email_html(
            profile=profile,
            selected=selected,
            watchlist=email_watchlist,
            source_used=source_used,
            stats=stats,
            watch_min=config.watchlist_min_score,
            watch_max=config.watchlist_max_score,
            language=output_language,
        )
        send_email(config, subject, html_body)
    else:
        logging.info("Nothing to report and SEND_EMPTY_REPORT=false. Email skipped.")

    logging.info("Done.")
