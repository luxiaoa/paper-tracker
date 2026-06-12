"""Academic paper sources.

Every fetcher returns a list of normalized :class:`Paper` objects. The search
queries, arXiv categories and keywords all come from the active profile, so no
topic is hard-coded here. The courtesy contact email used in the User-Agent and
Crossref ``mailto`` comes from config (``CONTACT_EMAIL``), never a baked-in value.
"""

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple
from urllib.parse import urlencode

import feedparser
import requests

from .config import Config
from .models import Paper
from .profile import Profile


# ============================================================
# Shared helpers
# ============================================================

def user_agent(config: Config) -> str:
    contact = config.contact_email or "anonymous@example.com"
    return f"paper-tracker/1.0 (mailto:{contact})"


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_arxiv_id(raw_id: str) -> str:
    arxiv_id = raw_id.rstrip("/").split("/")[-1]
    return re.sub(r"v\d+$", "", arxiv_id)


def parse_arxiv_datetime(entry, key: str) -> datetime:
    parsed = getattr(entry, f"{key}_parsed", None)
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc)

    raw = getattr(entry, key, None)
    if raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def parse_date_to_utc(date_str) -> "datetime | None":
    if not date_str:
        return None
    date_str = str(date_str).strip()
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
            return datetime.fromisoformat(date_str).replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(date_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


def local_keyword_hit(paper: Paper, profile: Profile) -> bool:
    if not profile.keywords:
        return True
    text = f"{paper.title}\n{paper.abstract}\n{' '.join(paper.categories)}".lower()
    return any(keyword in text for keyword in profile.keywords)


def get_with_retry(
    url: str,
    headers: dict,
    timeout: tuple = (10, 120),
    max_attempts: int = 5,
    initial_wait_seconds: int = 20,
) -> requests.Response:
    """Robust GET that backs off on timeouts, connection errors, 429/5xx and
    rate-limit bodies."""
    wait_seconds = initial_wait_seconds

    for attempt in range(1, max_attempts + 1):
        try:
            logging.info("HTTP request attempt %d/%d", attempt, max_attempts)
            response = requests.get(url, headers=headers, timeout=timeout)
            body_preview = response.text[:500] if response.text else ""

            if response.status_code in (429, 500, 502, 503, 504):
                logging.warning("HTTP %s. Wait %ss before retry.", response.status_code, wait_seconds)
                time.sleep(wait_seconds)
                wait_seconds *= 2
                continue

            if "Rate exceeded" in body_preview:
                logging.warning("Response contains 'Rate exceeded'. Wait %ss before retry.", wait_seconds)
                time.sleep(wait_seconds)
                wait_seconds *= 2
                continue

            response.raise_for_status()
            return response

        except requests.exceptions.ReadTimeout:
            logging.warning("Read timeout. Wait %ss before retry.", wait_seconds)
            time.sleep(wait_seconds)
            wait_seconds *= 2
        except requests.exceptions.ConnectionError as e:
            logging.warning("Connection error: %s. Wait %ss before retry.", e, wait_seconds)
            time.sleep(wait_seconds)
            wait_seconds *= 2
        except requests.exceptions.HTTPError as e:
            logging.warning("HTTP error: %s. Wait %ss before retry.", e, wait_seconds)
            time.sleep(wait_seconds)
            wait_seconds *= 2

    raise RuntimeError(f"Failed to fetch URL after retries: {url}")


# ============================================================
# Source 1: arXiv
# ============================================================

def fetch_arxiv_papers(config: Config, profile: Profile) -> List[Paper]:
    params = {
        "search_query": profile.arxiv_categories,
        "start": 0,
        "max_results": config.max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = "https://export.arxiv.org/api/query?" + urlencode(params)
    headers = {"User-Agent": user_agent(config)}

    cache_dir = Path("data/cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / "arxiv_latest.xml"

    use_cache = False
    if cache_file.exists():
        cache_age = datetime.now(timezone.utc) - datetime.fromtimestamp(
            cache_file.stat().st_mtime, tz=timezone.utc
        )
        if cache_age < timedelta(hours=6):
            use_cache = True

    if use_cache:
        logging.info("Using cached arXiv response: %s", cache_file)
        response_text = cache_file.read_text(encoding="utf-8")
    else:
        logging.info("Fetching arXiv papers...")
        response = get_with_retry(url, headers=headers, timeout=(10, 120))
        response_text = response.text
        cache_file.write_text(response_text, encoding="utf-8")
        time.sleep(3)  # be friendly to arXiv

    feed = feedparser.parse(response_text)
    since_time = datetime.now(timezone.utc) - timedelta(days=config.since_days)
    papers: List[Paper] = []

    for entry in feed.entries:
        published_dt = parse_arxiv_datetime(entry, "published")
        updated_dt = parse_arxiv_datetime(entry, "updated")
        if published_dt < since_time:
            continue

        arxiv_id = normalize_arxiv_id(getattr(entry, "id", ""))
        title = clean_text(getattr(entry, "title", ""))
        abstract = clean_text(getattr(entry, "summary", ""))

        authors = []
        for author in getattr(entry, "authors", []):
            name = author.get("name") if isinstance(author, dict) else getattr(author, "name", None)
            if name:
                authors.append(name)

        categories = []
        for tag in getattr(entry, "tags", []):
            term = tag.get("term") if isinstance(tag, dict) else getattr(tag, "term", None)
            if term:
                categories.append(term)

        papers.append(
            Paper(
                paper_id=f"arxiv:{arxiv_id}",
                source="arxiv",
                title=title,
                abstract=abstract,
                authors=authors,
                published=published_dt.isoformat(),
                updated=updated_dt.isoformat(),
                url=f"https://arxiv.org/abs/{arxiv_id}",
                pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
                categories=categories,
            )
        )

    logging.info("Fetched %d recent arXiv papers.", len(papers))
    return papers


# ============================================================
# Source 2: Semantic Scholar
# ============================================================

def fetch_semantic_scholar_papers(config: Config, profile: Profile) -> List[Paper]:
    fields = ",".join(
        ["title", "abstract", "authors", "year", "venue", "publicationDate",
         "citationCount", "url", "externalIds", "openAccessPdf"]
    )
    query = profile.search_queries[0] if profile.search_queries else profile.topic_description
    params = {"query": query, "limit": min(config.max_results, 100), "fields": fields}
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urlencode(params)

    headers = {"User-Agent": user_agent(config)}
    if config.semantic_scholar_api_key:
        headers["x-api-key"] = config.semantic_scholar_api_key

    logging.info("Fetching Semantic Scholar papers...")
    response = get_with_retry(url, headers=headers, timeout=(10, 120))
    data = response.json()

    papers: List[Paper] = []
    since_time = datetime.now(timezone.utc) - timedelta(days=config.since_days)

    for item in data.get("data", []):
        title = clean_text(item.get("title", ""))
        abstract = clean_text(item.get("abstract", ""))
        if not title:
            continue

        published_dt = parse_date_to_utc(item.get("publicationDate"))
        if not published_dt:
            year = item.get("year")
            try:
                published_dt = datetime(int(year), 1, 1, tzinfo=timezone.utc) if year else datetime.now(timezone.utc)
            except Exception:
                published_dt = datetime.now(timezone.utc)
        if published_dt < since_time:
            continue

        authors = [a.get("name") for a in item.get("authors", []) if a.get("name")]
        external_ids = item.get("externalIds") or {}
        stable_id = external_ids.get("ArXiv") or external_ids.get("DOI") or item.get("paperId") or title
        stable_id = str(stable_id).replace("/", "_").replace(":", "_")

        paper_url = item.get("url") or ""
        pdf_url = (item.get("openAccessPdf") or {}).get("url") or paper_url
        venue = item.get("venue") or "Semantic Scholar"

        categories = ["semantic_scholar", f"venue:{venue}", f"citationCount:{item.get('citationCount', 0)}"]
        if external_ids.get("ArXiv"):
            categories.append(f"arxiv:{external_ids['ArXiv']}")
        if external_ids.get("DOI"):
            categories.append(f"doi:{external_ids['DOI']}")

        papers.append(
            Paper(
                paper_id=f"s2:{stable_id}",
                source="semantic_scholar",
                title=title,
                abstract=abstract,
                authors=authors,
                published=published_dt.isoformat(),
                updated=published_dt.isoformat(),
                url=paper_url,
                pdf_url=pdf_url,
                categories=categories,
            )
        )

    logging.info("Fetched %d recent Semantic Scholar papers.", len(papers))
    return papers


# ============================================================
# Source 3: OpenAlex
# ============================================================

def reconstruct_openalex_abstract(inverted_index: dict) -> str:
    if not inverted_index:
        return ""
    position_to_word = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            position_to_word[pos] = word
    return " ".join(position_to_word[pos] for pos in sorted(position_to_word.keys()))


def fetch_openalex_papers(config: Config, profile: Profile) -> List[Paper]:
    since_date = (datetime.now(timezone.utc) - timedelta(days=config.since_days)).date().isoformat()
    headers = {"User-Agent": user_agent(config)}
    seen_ids = set()
    papers: List[Paper] = []
    per_query = max(5, min(25, config.max_results))
    since_time = datetime.now(timezone.utc) - timedelta(days=config.since_days)

    for query in profile.search_queries:
        if len(papers) >= config.max_results:
            break

        params = {
            "search": query,
            "filter": f"from_publication_date:{since_date}",
            "sort": "publication_date:desc",
            "per-page": per_query,
        }
        url = "https://api.openalex.org/works?" + urlencode(params)

        logging.info("Fetching OpenAlex papers for query: %s", query)
        response = get_with_retry(url, headers=headers, timeout=(10, 120), max_attempts=3)
        data = response.json()

        for item in data.get("results", []):
            if len(papers) >= config.max_results:
                break
            title = clean_text(item.get("title", ""))
            if not title:
                continue

            stable_id = (item.get("id") or title).rstrip("/").split("/")[-1]
            stable_id = str(stable_id).replace("/", "_").replace(":", "_")
            if stable_id in seen_ids:
                continue
            seen_ids.add(stable_id)

            published_dt = parse_date_to_utc(item.get("publication_date")) or datetime.now(timezone.utc)
            if published_dt < since_time:
                continue

            abstract = reconstruct_openalex_abstract(item.get("abstract_inverted_index") or {})
            authors = [
                (a.get("author") or {}).get("display_name")
                for a in item.get("authorships", [])
                if (a.get("author") or {}).get("display_name")
            ]
            doi = item.get("doi") or ""
            paper_url = doi or item.get("id") or ""
            venue = ((item.get("primary_location") or {}).get("source") or {}).get("display_name") or "OpenAlex"

            papers.append(
                Paper(
                    paper_id=f"openalex:{stable_id}",
                    source="openalex",
                    title=title,
                    abstract=abstract,
                    authors=authors,
                    published=published_dt.isoformat(),
                    updated=published_dt.isoformat(),
                    url=paper_url,
                    pdf_url=paper_url,
                    categories=["openalex", f"query:{query}", f"venue:{venue}",
                                f"citedBy:{item.get('cited_by_count', 0)}"],
                )
            )
        time.sleep(0.5)

    logging.info("Fetched %d recent OpenAlex papers.", len(papers))
    return papers


# ============================================================
# Source 4: Crossref
# ============================================================

def fetch_crossref_papers(config: Config, profile: Profile) -> List[Paper]:
    since_date = (datetime.now(timezone.utc) - timedelta(days=config.since_days)).date().isoformat()
    mailto = config.contact_email
    headers = {"User-Agent": user_agent(config)}
    seen_ids = set()
    papers: List[Paper] = []
    rows_per_query = max(5, min(20, config.max_results))

    for query in profile.search_queries:
        if len(papers) >= config.max_results:
            break

        params = {
            "query.bibliographic": query,
            "filter": f"from-pub-date:{since_date}",
            "sort": "published",
            "order": "desc",
            "rows": rows_per_query,
        }
        if mailto:
            params["mailto"] = mailto
        url = "https://api.crossref.org/works?" + urlencode(params)

        logging.info("Fetching Crossref papers for query: %s", query)
        try:
            response = get_with_retry(url, headers=headers, timeout=(10, 120),
                                      max_attempts=3, initial_wait_seconds=10)
        except Exception as e:
            logging.warning("Crossref query failed for %s: %s", query, e)
            continue

        items = response.json().get("message", {}).get("items", [])
        for item in items:
            if len(papers) >= config.max_results:
                break
            title_list = item.get("title") or []
            title = clean_text(title_list[0] if title_list else "")
            if not title:
                continue

            doi = item.get("DOI") or ""
            stable_id = str(doi or item.get("URL") or title).replace("/", "_").replace(":", "_")
            if stable_id in seen_ids:
                continue
            seen_ids.add(stable_id)

            abstract = clean_text(re.sub(r"<[^>]+>", "", item.get("abstract", "") or ""))
            authors = []
            for author in item.get("author", []) or []:
                name = clean_text(f"{author.get('given', '')} {author.get('family', '')}")
                if name:
                    authors.append(name)

            published_dt = datetime.now(timezone.utc)
            for date_key in ["published-print", "published-online", "published", "created"]:
                parts = (item.get(date_key) or {}).get("date-parts")
                if parts and parts[0]:
                    try:
                        p = parts[0]
                        published_dt = datetime(
                            int(p[0]),
                            int(p[1]) if len(p) > 1 else 1,
                            int(p[2]) if len(p) > 2 else 1,
                            tzinfo=timezone.utc,
                        )
                    except Exception:
                        pass
                    break

            url_value = item.get("URL") or (f"https://doi.org/{doi}" if doi else "")
            container = item.get("container-title") or []
            venue = clean_text(container[0] if container else "Crossref")

            papers.append(
                Paper(
                    paper_id=f"crossref:{stable_id}",
                    source="crossref",
                    title=title,
                    abstract=abstract,
                    authors=authors,
                    published=published_dt.isoformat(),
                    updated=published_dt.isoformat(),
                    url=url_value,
                    pdf_url=url_value,
                    categories=["crossref", f"query:{query}", f"venue:{venue}",
                                f"doi:{doi}" if doi else "doi:N/A"],
                )
            )
        time.sleep(0.5)

    logging.info("Fetched %d recent Crossref papers.", len(papers))
    return papers


# ============================================================
# Source 5: DBLP
# ============================================================

def parse_dblp_authors(authors_obj) -> List[str]:
    if not authors_obj:
        return []
    raw_authors = authors_obj.get("author") if isinstance(authors_obj, dict) else authors_obj
    if not raw_authors:
        return []
    values = raw_authors if isinstance(raw_authors, list) else [raw_authors]

    authors = []
    for item in values:
        name = clean_text(item.get("text", "")) if isinstance(item, dict) else clean_text(str(item))
        if name:
            authors.append(name)
    return authors


def fetch_dblp_papers(config: Config, profile: Profile) -> List[Paper]:
    headers = {"User-Agent": user_agent(config)}
    seen_ids = set()
    papers: List[Paper] = []
    current_year = datetime.now(timezone.utc).year
    earliest_year = (datetime.now(timezone.utc) - timedelta(days=config.since_days)).year
    rows_per_query = max(5, min(30, config.max_results))

    for query in profile.search_queries:
        if len(papers) >= config.max_results:
            break

        params = {"q": query, "format": "json", "h": rows_per_query}
        url = "https://dblp.org/search/publ/api?" + urlencode(params)

        logging.info("Fetching DBLP papers for query: %s", query)
        try:
            response = get_with_retry(url, headers=headers, timeout=(10, 120),
                                      max_attempts=3, initial_wait_seconds=10)
        except Exception as e:
            logging.warning("DBLP query failed for %s: %s", query, e)
            continue

        hits = response.json().get("result", {}).get("hits", {}).get("hit", [])
        if isinstance(hits, dict):
            hits = [hits]

        for hit in hits:
            if len(papers) >= config.max_results:
                break
            info = hit.get("info", {}) if isinstance(hit, dict) else {}
            title = clean_text(info.get("title", ""))
            if not title:
                continue

            try:
                year = int(info.get("year"))
            except Exception:
                year = current_year
            if year < earliest_year:
                continue

            key = info.get("key") or info.get("doi") or info.get("url") or title
            stable_id = str(key).replace("/", "_").replace(":", "_")
            if stable_id in seen_ids:
                continue
            seen_ids.add(stable_id)

            authors = parse_dblp_authors(info.get("authors"))
            venue = clean_text(info.get("venue", "DBLP"))
            paper_type = clean_text(info.get("type", ""))
            doi = clean_text(info.get("doi", ""))
            url_value = info.get("ee") or info.get("url") or (f"https://doi.org/{doi}" if doi else "")

            # DBLP usually has no abstract; enrich with bibliographic context so
            # the LLM still has signal beyond the bare title.
            abstract = clean_text(
                f"DBLP bibliographic record. Venue: {venue}. Type: {paper_type}. Query: {query}. Year: {year}."
            )

            papers.append(
                Paper(
                    paper_id=f"dblp:{stable_id}",
                    source="dblp",
                    title=title,
                    abstract=abstract,
                    authors=authors,
                    published=datetime(year, 1, 1, tzinfo=timezone.utc).isoformat(),
                    updated=datetime(year, 1, 1, tzinfo=timezone.utc).isoformat(),
                    url=url_value,
                    pdf_url=url_value,
                    categories=["dblp", f"query:{query}", f"venue:{venue}",
                                f"type:{paper_type}", f"doi:{doi}" if doi else "doi:N/A"],
                )
            )
        time.sleep(0.5)

    logging.info("Fetched %d recent DBLP papers.", len(papers))
    return papers


# ============================================================
# Multi-source aggregation & selection
# ============================================================

def title_dedup_key(title: str) -> str:
    return re.sub(r"\W+", "", title.lower())[:160]


def fetch_multi_source_papers(config: Config, profile: Profile) -> List[Paper]:
    all_papers: List[Paper] = []
    seen_keys = set()

    source_fetchers = []
    if config.enable_arxiv:
        source_fetchers.append(("arxiv", fetch_arxiv_papers))
    if config.enable_openalex:
        source_fetchers.append(("openalex", fetch_openalex_papers))
    if config.enable_crossref:
        source_fetchers.append(("crossref", fetch_crossref_papers))
    if config.enable_dblp:
        source_fetchers.append(("dblp", fetch_dblp_papers))
    if config.enable_semantic_scholar:
        source_fetchers.append(("semantic_scholar", fetch_semantic_scholar_papers))

    for source_name, fetcher in source_fetchers:
        try:
            logging.info("Fetching source in multi mode: %s", source_name)
            papers = fetcher(config, profile)
        except Exception as e:
            logging.exception("Source %s failed in multi mode: %s", source_name, e)
            continue

        for paper in papers:
            title_key = title_dedup_key(paper.title)
            dedup_key = paper.paper_id or title_key
            if title_key in seen_keys or dedup_key in seen_keys:
                continue
            seen_keys.add(title_key)
            seen_keys.add(dedup_key)
            all_papers.append(paper)
            if len(all_papers) >= config.max_results:
                break
        if len(all_papers) >= config.max_results:
            break

    logging.info("Fetched %d papers from multi sources.", len(all_papers))
    return all_papers


def fetch_papers(config: Config, profile: Profile) -> Tuple[str, List[Paper]]:
    source = config.paper_source
    single = {
        "arxiv": fetch_arxiv_papers,
        "semantic_scholar": fetch_semantic_scholar_papers,
        "openalex": fetch_openalex_papers,
        "crossref": fetch_crossref_papers,
        "dblp": fetch_dblp_papers,
    }

    if source in single:
        return source, single[source](config, profile)

    if source == "multi":
        return "multi", fetch_multi_source_papers(config, profile)

    if source != "auto":
        raise RuntimeError(
            "Invalid PAPER_SOURCE. Use: arxiv, semantic_scholar, openalex, crossref, dblp, multi, auto"
        )

    # auto: try each source until one returns papers.
    errors = []
    for name, fetcher in [
        ("arxiv", fetch_arxiv_papers),
        ("openalex", fetch_openalex_papers),
        ("crossref", fetch_crossref_papers),
        ("dblp", fetch_dblp_papers),
        ("semantic_scholar", fetch_semantic_scholar_papers),
    ]:
        try:
            logging.info("Trying source: %s", name)
            papers = fetcher(config, profile)
            if papers:
                logging.info("Using source: %s", name)
                return name, papers
            errors.append(f"{name}: returned 0 papers")
        except Exception as e:
            logging.exception("Source %s failed: %s", name, e)
            errors.append(f"{name}: {repr(e)}")

    raise RuntimeError("All paper sources failed. Details:\n" + "\n".join(errors))
