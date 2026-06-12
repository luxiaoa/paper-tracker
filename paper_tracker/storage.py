"""SQLite persistence so already-seen papers are never re-processed or re-sent."""

import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from .models import Paper, PaperAnalysis


def init_db(db_path: str) -> None:
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS papers (
            paper_id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT,
            published TEXT,
            first_seen_at TEXT NOT NULL,
            processed_at TEXT NOT NULL,
            pushed INTEGER NOT NULL,
            relevance_score INTEGER,
            priority TEXT,
            analysis_json TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def already_processed(db_path: str, paper_id: str) -> bool:
    conn = sqlite3.connect(db_path)
    row = conn.execute(
        "SELECT paper_id FROM papers WHERE paper_id = ?",
        (paper_id,),
    ).fetchone()
    conn.close()
    return row is not None


def save_result(
    db_path: str,
    paper: Paper,
    analysis: Optional[PaperAnalysis],
    pushed: bool,
) -> None:
    now = datetime.now(timezone.utc).isoformat()

    if analysis:
        score = analysis.relevance_score
        priority = analysis.priority
        analysis_json = analysis.model_dump_json()
    else:
        score = None
        priority = "local_skip"
        analysis_json = None

    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO papers (
            paper_id, source, title, url, published,
            first_seen_at, processed_at,
            pushed, relevance_score, priority, analysis_json
        )
        VALUES (
            ?, ?, ?, ?, ?,
            COALESCE((SELECT first_seen_at FROM papers WHERE paper_id = ?), ?),
            ?, ?, ?, ?, ?
        )
        """,
        (
            paper.paper_id,
            paper.source,
            paper.title,
            paper.url,
            paper.published,
            paper.paper_id,
            now,
            now,
            1 if pushed else 0,
            score,
            priority,
            analysis_json,
        ),
    )
    conn.commit()
    conn.close()
    logging.debug("Saved result for %s", paper.paper_id)
