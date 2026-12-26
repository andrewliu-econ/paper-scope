from __future__ import annotations

import argparse
import copy
import csv
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from institution_rules import load_exclusions, load_name_overrides

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "journals.json"
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
OPENALEX_API = "https://api.openalex.org"
USER_AGENT = "MainlandChinaEconRanking/1.0"
CJK_RE = re.compile(r"[\u3400-\u9fff]")
REVIEW_ACK_RE = re.compile(
    r"\b(?:thank|acknowledg|conference|workshop|seminar|summer institute|meeting|discussants?|participants?)\b",
    re.IGNORECASE,
)

WORK_SELECT = ",".join(
    [
        "id",
        "doi",
        "title",
        "publication_year",
        "type",
        "is_paratext",
        "primary_location",
        "authorships",
        "primary_topic",
    ]
)
INSTITUTION_SELECT = ",".join(
    [
        "id",
        "display_name",
        "display_name_acronyms",
        "display_name_alternatives",
        "ror",
        "country_code",
        "type",
    ]
)


class OpenAlexError(RuntimeError):
    pass


def normalize_openalex_id(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().rstrip("/")
    return value.rsplit("/", 1)[-1]


def normalize_ror(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().rstrip("/")
    if "ror.org/" in value:
        return value.rsplit("/", 1)[-1]
    return value


def load_accepted_papers(path: Path | None = None) -> list[dict[str, Any]]:
    config_path = path or (ROOT / "config" / "accepted_papers.json")
    if not config_path.exists():
        return []
    with config_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    papers = payload.get("papers") or []
    return [item for item in papers if isinstance(item, dict)]


def load_article_filter_patterns(path: Path | None = None) -> tuple[str, ...]:
    config_path = path or (ROOT / "config" / "article_filters.json")
    if not config_path.exists():
        return ()
    with config_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return tuple(str(pattern) for pattern in payload.get("excluded_title_patterns", []) if str(pattern).strip())


def is_excluded_non_research_work(work: dict[str, Any], title_patterns: tuple[re.Pattern[str], ...]) -> bool:
    title = str(work.get("title") or "").strip()
    return any(pattern.search(title) for pattern in title_patterns)


def load_affiliation_overrides(path: Path | None = None) -> dict[str, dict[str, Any]]:
    config_path = path or (ROOT / "config" / "affiliation_overrides.json")
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return {str(key): value for key, value in payload.items() if isinstance(value, dict)}


def apply_affiliation_overrides(
    work: dict[str, Any], overrides: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Apply manually verified author-affiliation corrections to a work."""
    if not overrides:
        return work
    work_id = normalize_openalex_id(work.get("id"))
    specification = overrides.get(work_id or "")
    if not specification:
        return work

    corrected = copy.deepcopy(work)
    author_rules = specification.get("authors") or {}
    for authorship in corrected.get("authorships") or []:
        raw_name = str(authorship.get("raw_author_name") or "").strip()
        display_name = str((authorship.get("author") or {}).get("display_name") or "").strip()
        rule = author_rules.get(raw_name) or author_rules.get(display_name)
        if not rule:
            continue
        institutions = []
        for item in rule.get("institutions") or []:
            institution_id = normalize_openalex_id(item.get("id"))
            ror = normalize_ror(item.get("ror"))
            institutions.append(
                {
                    "id": f"https://openalex.org/{institution_id}" if institution_id else None,
                    "display_name": item.get("display_name"),
                    "ror": f"https://ror.org/{ror}" if ror else None,
                    "country_code": item.get("country_code", "CN"),
                    "type": item.get("type", "education"),
                    "lineage": [f"https://openalex.org/{institution_id}"] if institution_id else [],
                }
            )
        mode = str(rule.get("mode", "replace")).lower()
        if mode == "add":
            existing = authorship.get("institutions") or []
            authorship["institutions"] = existing + institutions
        else:
            authorship["institutions"] = institutions
        if rule.get("raw_affiliation_string"):
            authorship["raw_affiliation_strings"] = [rule["raw_affiliation_string"]]
    return corrected


def load_journals(selected_keys: set[str] | None = None) -> list[dict[str, Any]]:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    journals = payload["journals"]
    if selected_keys:
        journals = [journal for journal in journals if journal["key"] in selected_keys]
        missing = selected_keys - {journal["key"] for journal in journals}
        if missing:
            raise ValueError(f"Unknown journal key(s): {', '.join(sorted(missing))}")
    return journals


def build_session() -> requests.Session:
    retries = Retry(
        total=5,
        connect=5,
        read=5,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
    )
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    adapter = HTTPAdapter(max_retries=retries, pool_connections=4, pool_maxsize=4)
    session.mount("https://", adapter)
    return session


class OpenAlexClient:
    def __init__(
        self,
        session: requests.Session,
        api_key: str = "",
        mailto: str = "",
        request_interval: float = 0.2,
    ) -> None:
        self.session = session
        self.api_key = api_key.strip()
        self.mailto = mailto.strip()
        self.request_interval = request_interval
        self.last_request_at = 0.0

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        elapsed = time.monotonic() - self.last_request_at
        if elapsed < self.request_interval:
            time.sleep(self.request_interval - elapsed)
        request_params = dict(params)
        if self.api_key:
            request_params["api_key"] = self.api_key
        if self.mailto:
            request_params["mailto"] = self.mailto
        try:
            response = self.session.get(
                f"{OPENALEX_API}{path}", params=request_params, timeout=60
            )
        except requests.RequestException as exc:
            raise OpenAlexError(f"OpenAlex request failed: {exc}") from exc
        self.last_request_at = time.monotonic()
        if response.status_code >= 400:
            detail = response.text[:500]
            raise OpenAlexError(
                f"OpenAlex returned HTTP {response.status_code} for {response.url}: {detail}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise OpenAlexError("OpenAlex returned invalid JSON.") from exc

    def fetch_journal_works(
        self,
        journal: dict[str, Any],
        from_year: int,
        to_year: int,
        cache_file: Path,
        refresh: bool,
        types: tuple[str, ...],
    ) -> int:
        if cache_file.exists() and not refresh:
            count = sum(1 for line in cache_file.open("r", encoding="utf-8") if line.strip())
            print(f"  cache: {count:,} works")
            return count

        filter_value = ",".join(
            [
                f"primary_location.source.id:{journal['openalex_id']}",
                f"from_publication_date:{from_year}-01-01",
                f"to_publication_date:{to_year}-12-31",
                "authorships.institutions.country_code:CN",
                f"type:{'|'.join(types)}",
                "is_paratext:false",
            ]
        )
        per_page = 200
        params = {
            "filter": filter_value,
            "per-page": per_page,
            "select": WORK_SELECT,
        }
        if self.api_key:
            params["cursor"] = "*"
        else:
            params["page"] = 1

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        temp_file = cache_file.with_suffix(cache_file.suffix + ".tmp")
        seen: set[str] = set()
        count = 0
        api_count: int | None = None
        page = 0
        with temp_file.open("w", encoding="utf-8", newline="\n") as handle:
            while True:
                page += 1
                payload = self._get("/works", params)
                if api_count is None:
                    api_count = int(payload.get("meta", {}).get("count", 0))
                results = payload.get("results", [])
                for work in results:
                    work_id = normalize_openalex_id(work.get("id"))
                    if not work_id or work_id in seen:
                        continue
                    seen.add(work_id)
                    handle.write(json.dumps(work, ensure_ascii=False) + "\n")
                    count += 1
                next_cursor = payload.get("meta", {}).get("next_cursor")
                print(
                    f"  page {page}: {len(results):>3} results"
                    + (f" / API count {api_count:,}" if api_count is not None else "")
                )
                if not results:
                    break
                if self.api_key:
                    if not next_cursor:
                        break
                    params["cursor"] = next_cursor
                else:
                    if api_count is not None and api_count > 10_000:
                        raise OpenAlexError(
                            "This query has more than 10,000 results; an OpenAlex API key is "
                            "required for cursor paging. Set OPENALEX_API_KEY or --api-key."
                        )
                    if len(results) < per_page or page * per_page >= (api_count or 0):
                        break
                    params["page"] = page + 1

        temp_file.replace(cache_file)
        metadata = {
            "journal_key": journal["key"],
            "source_id": journal["openalex_id"],
            "from_year": from_year,
            "to_year": to_year,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "api_count": api_count,
            "deduplicated_count": count,
        }
        cache_file.with_suffix(".meta.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"  saved: {count:,} works")
        return count

    def enrich_institutions(self, openalex_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = sorted({value for value in openalex_ids if value})
        output: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 25):
            batch = ids[start : start + 25]
            payload = self._get(
                "/institutions",
                {
                    "filter": f"id:{'|'.join(batch)}",
                    "per-page": 50,
                    "select": INSTITUTION_SELECT,
                },
            )
            for item in payload.get("results", []):
                institution_id = normalize_openalex_id(item.get("id"))
                if institution_id:
                    output[institution_id] = item
        missing = [institution_id for institution_id in ids if institution_id not in output]
        for institution_id in missing:
            payload = self._get(
                f"/institutions/{institution_id}", {"select": INSTITUTION_SELECT}
            )
            output[institution_id] = payload
        print(f"  enriched {len(output):,} institutions")
        return output


def icontains_cjk(value: str) -> bool:
    return bool(CJK_RE.search(value or ""))


def extract_cjk_name(item: dict[str, Any]) -> str | None:
    alternatives = item.get("display_name_alternatives") or []
    for candidate in alternatives:
        if isinstance(candidate, str) and icontains_cjk(candidate):
            return candidate.strip()
    return None


def _eligible_institution_records(
    work: dict[str, Any], excluded_ids: set[str] | None = None
) -> list[dict[str, Any]]:
    """Collect eligible affiliation records and attach canonical institution keys."""
    excluded = excluded_ids or set()
    candidates: list[dict[str, Any]] = []
    rors_by_openalex_id: dict[str, set[str]] = defaultdict(set)

    for author_index, authorship in enumerate(work.get("authorships") or []):
        for institution in authorship.get("institutions") or []:
            if institution.get("country_code") != "CN":
                continue
            if institution.get("type") != "education":
                continue
            openalex_id = normalize_openalex_id(institution.get("id"))
            if openalex_id and openalex_id in excluded:
                continue
            ror = normalize_ror(institution.get("ror"))
            if openalex_id and ror:
                rors_by_openalex_id[openalex_id].add(ror)
            if not openalex_id and not ror:
                continue
            candidates.append(
                {
                    "author_index": author_index,
                    "openalex_id": openalex_id,
                    "ror": ror,
                    "name_en": (institution.get("display_name") or "").strip(),
                }
            )

    records: list[dict[str, Any]] = []
    for candidate in candidates:
        openalex_id = candidate["openalex_id"]
        known_rors = rors_by_openalex_id.get(openalex_id or "", set())
        ror = candidate["ror"] or (next(iter(known_rors)) if len(known_rors) == 1 else None)
        key = f"ror:{ror}" if ror else f"openalex:{openalex_id}"
        records.append({**candidate, "key": key, "ror": ror})
    return records


def extract_paper_institutions(
    work: dict[str, Any], excluded_ids: set[str] | None = None
) -> dict[str, dict[str, Any]]:
    """Return unique mainland education institutions for one article.

    The key is ROR when available, otherwise the OpenAlex institution ID. This
    removes duplicate affiliations on the same paper before article counting.
    """
    institutions: dict[str, dict[str, Any]] = {}
    for record in _eligible_institution_records(work, excluded_ids):
        key = record["key"]
        institutions[key] = {
            "key": key,
            "ror": record["ror"],
            "openalex_id": record["openalex_id"],
            "name_en": record["name_en"],
        }
    return institutions


def extract_paper_authors(
    work: dict[str, Any], excluded_ids: set[str] | None = None
) -> list[dict[str, Any]]:
    """Map each author to eligible mainland affiliations and audit evidence."""
    authorships = work.get("authorships") or []
    authors: dict[int, dict[str, Any]] = {}
    for record in _eligible_institution_records(work, excluded_ids):
        author_index = record["author_index"]
        authorship = authorships[author_index] if author_index < len(authorships) else {}
        if author_index not in authors:
            author = authorship.get("author") or {}
            name = (
                authorship.get("raw_author_name")
                or author.get("display_name")
                or "Unknown author"
            )
            authors[author_index] = {
                "name": str(name).strip(),
                "institutions": set(),
                "raw_affiliations": set(),
            }
        authors[author_index]["institutions"].add(record["key"])
        for raw_affiliation in authorship.get("raw_affiliation_strings") or []:
            if str(raw_affiliation).strip():
                authors[author_index]["raw_affiliations"].add(str(raw_affiliation).strip())

    output = []
    for index in sorted(authors):
        institution_keys = sorted(authors[index]["institutions"])
        raw_affiliations = sorted(authors[index]["raw_affiliations"])
        flags = []
        if len(institution_keys) > 1:
            flags.append("multiple_mainland_institutions")
        if len(raw_affiliations) > 1:
            flags.append("multiple_affiliation_strings")
        if any(REVIEW_ACK_RE.search(value) for value in raw_affiliations):
            flags.append("acknowledgment_like_affiliation")
        output.append(
            {
                "name": authors[index]["name"],
                "institutions": institution_keys,
                "raw_affiliations": raw_affiliations,
                "review_flags": flags,
            }
        )
    return output


def is_finance_management_science(work: dict[str, Any]) -> bool:
    primary_topic = work.get("primary_topic") or {}
    subfield = primary_topic.get("subfield") or {}
    return str(subfield.get("display_name", "")).strip().casefold() == "finance"


def read_cache(cache_file: Path) -> list[dict[str, Any]]:
    if not cache_file.exists():
        raise FileNotFoundError(f"Missing cache file: {cache_file}. Run fetch first.")
    works: list[dict[str, Any]] = []
    with cache_file.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                works.append(json.loads(line))
    return works


def write_site_data(
    journals: list[dict[str, Any]],
    journal_works: dict[str, list[dict[str, Any]]],
    enriched: dict[str, dict[str, Any]],
    from_year: int,
    to_year: int,
    name_overrides: dict[str, str] | None = None,
    excluded_ids: set[str] | None = None,
    affiliation_overrides: dict[str, dict[str, Any]] | None = None,
    excluded_title_patterns: tuple[str, ...] = (),
    accepted_papers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    institutions: dict[str, dict[str, Any]] = {}
    works_out: list[dict[str, Any]] = []
    journal_counts: dict[str, int] = {}
    journal_institution_keys: dict[str, set[str]] = {}
    ms_candidates = 0
    ms_included = 0
    non_research_excluded = 0
    seen_work_ids: set[str] = set()
    compiled_title_patterns = tuple(re.compile(pattern) for pattern in excluded_title_patterns)

    for journal in journals:
        key = journal["key"]
        journal_counts[key] = 0
        journal_institution_keys.setdefault(key, set())
        for work in journal_works.get(key, []):
            work = apply_affiliation_overrides(work, affiliation_overrides)
            if is_excluded_non_research_work(work, compiled_title_patterns):
                non_research_excluded += 1
                continue
            work_id = normalize_openalex_id(work.get("id"))
            if not work_id or work_id in seen_work_ids:
                continue
            if journal.get("section_filter") == "finance":
                ms_candidates += 1
                if not is_finance_management_science(work):
                    continue
                ms_included += 1
            paper_institutions = extract_paper_institutions(work, excluded_ids)
            if not paper_institutions:
                continue

            seen_work_ids.add(work_id)
            journal_counts[key] += 1
            institution_keys: list[str] = []
            for institution_key, raw in paper_institutions.items():
                institution_keys.append(institution_key)
                journal_institution_keys[key].add(institution_key)
                current = institutions.setdefault(
                    institution_key,
                    {
                        "key": institution_key,
                        "ror": raw.get("ror") or "",
                        "openalex_id": raw.get("openalex_id") or "",
                        "name": raw.get("name_en") or "Unknown institution",
                        "name_en": raw.get("name_en") or "Unknown institution",
                        "name_zh": "",
                    },
                )
                if raw.get("name_en"):
                    current["name_en"] = raw["name_en"]

            work_id_normalized = normalize_openalex_id(work.get("id"))
            identifier = (work.get("id") or "").rstrip("/").rsplit("/", 1)[-1]
            authors = extract_paper_authors(work, excluded_ids)
            review_flags = sorted(
                {
                    flag
                    for author in authors
                    for flag in author.get("review_flags", [])
                }
            )
            works_out.append(
                {
                    "id": identifier,
                    "doi": (work.get("doi") or "").strip(),
                    "title": (work.get("title") or "Untitled").strip(),
                    "year": int(work.get("publication_year") or 0),
                    "journal": key,
                    "institutions": sorted(set(institution_keys)),
                    "authors": authors,
                    "review_flags": review_flags,
                    "status": "published",
                }
            )

    # Merge manually verified accepted/in-press papers after published records.
    published_dois = {
        str(work.get("doi") or "").strip().lower()
        for work in works_out
        if str(work.get("doi") or "").strip()
    }
    journals_by_key = {journal["key"]: journal for journal in journals}
    for index, accepted in enumerate(accepted_papers or [], start=1):
        journal_key = str(accepted.get("journal_key") or "").strip()
        if journal_key not in journals_by_key:
            raise ValueError(f"Accepted paper #{index} has unknown journal_key: {journal_key!r}")
        doi = str(accepted.get("doi") or "").strip()
        if doi and doi.lower() in published_dois:
            continue
        title = str(accepted.get("title") or "").strip()
        if not title:
            raise ValueError(f"Accepted paper #{index} is missing a title.")
        accepted_id = str(accepted.get("id") or f"accepted-{journal_key}-{index}")
        if accepted_id in seen_work_ids:
            raise ValueError(f"Duplicate accepted paper id: {accepted_id}")
        seen_work_ids.add(accepted_id)

        accepted_authors: list[dict[str, Any]] = []
        accepted_institution_keys: set[str] = set()
        for author in accepted.get("authors") or []:
            author_name = str(author.get("name") or "").strip()
            if not author_name:
                continue
            author_keys: list[str] = []
            for openalex_id in author.get("openalex_institution_ids") or []:
                normalized_id = normalize_openalex_id(str(openalex_id))
                item = enriched.get(normalized_id or "")
                if not item:
                    raise ValueError(
                        f"Accepted paper {accepted_id!r} references unknown institution {openalex_id!r}"
                    )
                if item.get("country_code") != "CN" or item.get("type") != "education":
                    continue
                if normalized_id in (excluded_ids or set()):
                    continue
                ror = normalize_ror(item.get("ror"))
                inst_key = f"ror:{ror}" if ror else f"openalex:{normalized_id}"
                author_keys.append(inst_key)
                accepted_institution_keys.add(inst_key)
                institutions.setdefault(
                    inst_key,
                    {
                        "key": inst_key,
                        "ror": ror or "",
                        "openalex_id": normalized_id or "",
                        "name": item.get("display_name") or "Unknown institution",
                        "name_en": item.get("display_name") or "Unknown institution",
                        "name_zh": "",
                    },
                )
            if author_keys:
                source_note = accepted.get("source_url") or "Manual accepted-paper registry"
                accepted_authors.append(
                    {
                        "name": author_name,
                        "institutions": sorted(set(author_keys)),
                        "raw_affiliations": [f"Manual verification: {source_note}"],
                        "review_flags": [],
                    }
                )
        if not accepted_authors:
            continue
        source_url = str(accepted.get("source_url") or "").strip()
        works_out.append(
            {
                "id": accepted_id,
                "doi": doi,
                "title": title,
                "year": int(accepted.get("year") or to_year),
                "journal": journal_key,
                "institutions": sorted(accepted_institution_keys),
                "authors": accepted_authors,
                "review_flags": [],
                "status": "accepted",
                "source_url": source_url,
            }
        )
        journal_counts[journal_key] = journal_counts.get(journal_key, 0) + 1
        journal_institution_keys.setdefault(journal_key, set()).update(accepted_institution_keys)

    # Resolve Chinese names and canonical OpenAlex institution records.
    overrides = name_overrides or {}
    for institution in institutions.values():
        openalex_id = institution.get("openalex_id") or ""
        item = enriched.get(openalex_id, {})
        if item:
            if item.get("display_name"):
                institution["name_en"] = item["display_name"]
            cjk_name = extract_cjk_name(item)
            if cjk_name:
                institution["name_zh"] = cjk_name
        override = overrides.get(openalex_id)
        if override:
            institution["name_zh"] = override
        institution["name"] = institution.get("name_zh") or institution.get("name_en")

    journals_out = []
    for journal in journals:
        key = journal["key"]
        year_counts = Counter(
            work["year"] for work in works_out if work["journal"] == key and work["year"]
        )
        journals_out.append(
            {
                "key": key,
                "name": journal["name"],
                "short_name": journal["short_name"],
                "tier": journal["tier"],
                "discipline": journal["discipline"],
                "section_filter": journal.get("section_filter"),
                "work_count": journal_counts.get(key, 0),
                "institution_count": len(journal_institution_keys.get(key, set())),
                "year_counts": {str(year): year_counts.get(year, 0) for year in range(from_year, to_year + 1)},
            }
        )

    institution_list = sorted(institutions.values(), key=lambda item: item["name"].casefold())
    year_overview = Counter(work["year"] for work in works_out)
    metadata = {
        "source": "OpenAlex",
        "source_url": "https://openalex.org",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "from_year": from_year,
        "to_year": to_year,
        "country_filter": "CN (mainland China, excluding HK/MO/TW)",
        "institution_filter": "type=education",
        "dedup_rule": "same institution counts at most once per article",
        "management_science_rule": "primary topic subfield = Finance",
        "total_journals": len(journals),
        "total_works": len(works_out),
        "total_institutions": len(institution_list),
        "management_science_candidates": ms_candidates,
        "management_science_included": ms_included,
        "non_research_excluded": non_research_excluded,
        "review_record_count": sum(1 for work in works_out if work.get("review_flags")),
        "accepted_record_count": sum(1 for work in works_out if work.get("status") == "accepted"),
        "year_counts": {str(year): year_overview.get(year, 0) for year in range(from_year, to_year + 1)},
        "notes": [
            "OpenAlex publication metadata may lag the publisher's latest issues, especially for 2026.",
            "A small manual list excludes research institutes that OpenAlex incorrectly types as education.",
            "Manually verified author-affiliation corrections are stored in config/affiliation_overrides.json.",
            "Non-research items such as comments, replies, corrections, errata and editorial introductions are excluded.",
            "Manually verified accepted/in-press papers are stored in config/accepted_papers.json and labeled separately.",
            "A paper is counted once for each distinct mainland university appearing in its affiliations.",
            "Only institutions with country_code=CN and type=education are included.",
            "Management Science is restricted to works whose OpenAlex primary topic is in the Finance subfield.",
        ],
    }
    return {
        "meta": metadata,
        "journals": journals_out,
        "institutions": institution_list,
        "works": sorted(works_out, key=lambda item: (item["year"], item["journal"], item["title"])),
    }


def write_affiliation_audit(payload: dict[str, Any]) -> None:
    institutions = {item["key"]: item for item in payload.get("institutions", [])}
    fields = [
        "journal",
        "year",
        "title",
        "work_id",
        "doi",
        "official_url",
        "author",
        "assigned_mainland_institutions",
        "review_flags",
        "raw_affiliation_strings",
    ]

    def rows_for(flagged_only: bool) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for work in payload.get("works", []):
            if flagged_only and not work.get("review_flags"):
                continue
            for author in work.get("authors", []):
                if flagged_only and not author.get("review_flags"):
                    continue
                assigned = [
                    institutions.get(key, {}).get("name", key)
                    for key in author.get("institutions", [])
                ]
                rows.append(
                    {
                        "journal": work.get("journal", ""),
                        "year": work.get("year", ""),
                        "title": work.get("title", ""),
                        "work_id": work.get("id", ""),
                        "doi": work.get("doi", ""),
                        "official_url": work.get("doi") or work.get("source_url") or f"https://openalex.org/{work.get('id', '')}",
                        "author": author.get("name", ""),
                        "assigned_mainland_institutions": " | ".join(assigned),
                        "review_flags": " | ".join(author.get("review_flags", [])),
                        "raw_affiliation_strings": " || ".join(author.get("raw_affiliations", [])),
                    }
                )
        return rows

    for filename, flagged_only in (
        ("affiliation-audit.csv", True),
        ("affiliation-audit-full.csv", False),
    ):
        rows = rows_for(flagged_only)
        with (DATA_DIR / filename).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {filename}: {len(rows):,} author-affiliation rows.")


def write_outputs(payload: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    json_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (DATA_DIR / "ranking-data.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DATA_DIR / "ranking-data.js").write_text(
        f"window.RANKING_DATA = {json_text};\n", encoding="utf-8"
    )
    write_affiliation_audit(payload)
    print(
        f"Wrote data for {payload['meta']['total_works']:,} works and "
        f"{payload['meta']['total_institutions']:,} institutions."
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch OpenAlex metadata and build the mainland-China university publication dashboard."
    )
    parser.add_argument("--from-year", type=int, default=2018)
    parser.add_argument("--to-year", type=int, default=date.today().year)
    parser.add_argument(
        "--journals",
        nargs="*",
        help="Optional journal keys for a partial/test run. Omit to fetch all configured journals.",
    )
    parser.add_argument("--refresh", action="store_true", help="Ignore existing cache files.")
    parser.add_argument(
        "--cache-dir", type=Path, default=CACHE_DIR, help="Directory for per-journal JSONL caches."
    )
    parser.add_argument(
        "--output-dir", type=Path, default=DATA_DIR, help="Directory for generated site data."
    )
    parser.add_argument(
        "--api-key", default=os.environ.get("OPENALEX_API_KEY", ""), help="Optional OpenAlex API key."
    )
    parser.add_argument(
        "--mailto", default=os.environ.get("OPENALEX_MAILTO", ""), help="Optional contact email for OpenAlex polite pool."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.from_year > args.to_year:
        raise SystemExit("--from-year cannot be after --to-year")

    global CACHE_DIR, DATA_DIR
    CACHE_DIR = args.cache_dir.resolve()
    DATA_DIR = args.output_dir.resolve()

    selected_keys = set(args.journals) if args.journals else None
    journals = load_journals(selected_keys)
    types = ("article", "review")
    session = build_session()
    client = OpenAlexClient(
        session=session,
        api_key=args.api_key,
        mailto=args.mailto,
    )

    journal_works: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    print(f"Fetching {len(journals)} journals, {args.from_year}-{args.to_year}.")
    for index, journal in enumerate(journals, start=1):
        print(f"[{index:02d}/{len(journals):02d}] {journal['short_name']} - {journal['name']}")
        cache_file = CACHE_DIR / f"{journal['key']}_{args.from_year}_{args.to_year}.jsonl"
        try:
            client.fetch_journal_works(
                journal=journal,
                from_year=args.from_year,
                to_year=args.to_year,
                cache_file=cache_file,
                refresh=args.refresh,
                types=types,
            )
            journal_works[journal["key"]] = read_cache(cache_file)
        except Exception as exc:  # Keep already-created caches; report all failures at the end.
            errors.append(f"{journal['key']}: {exc}")
            print(f"  ERROR: {exc}", file=sys.stderr)

    if errors:
        print("\nSome journals could not be fetched:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        print("Re-run the same command; successful caches will be reused.", file=sys.stderr)
        return 1

    print("Resolving institution names...")
    name_overrides = load_name_overrides()
    excluded_ids = load_exclusions()
    affiliation_overrides = load_affiliation_overrides()
    excluded_title_patterns = load_article_filter_patterns()
    accepted_papers = load_accepted_papers()
    all_institution_ids: set[str] = set()
    for accepted in accepted_papers:
        for author in accepted.get("authors") or []:
            for institution_id in author.get("openalex_institution_ids") or []:
                normalized = normalize_openalex_id(str(institution_id))
                if normalized:
                    all_institution_ids.add(normalized)
    for works in journal_works.values():
        for work in works:
            for raw in extract_paper_institutions(work, excluded_ids).values():
                if raw.get("openalex_id"):
                    all_institution_ids.add(raw["openalex_id"])
    try:
        enriched = client.enrich_institutions(all_institution_ids)
    except Exception as exc:
        print(f"Warning: institution enrichment failed: {exc}", file=sys.stderr)
        enriched = {}

    payload = write_site_data(
        journals=journals,
        journal_works=journal_works,
        enriched=enriched,
        from_year=args.from_year,
        to_year=args.to_year,
        name_overrides=name_overrides,
        excluded_ids=excluded_ids,
        affiliation_overrides=affiliation_overrides,
        excluded_title_patterns=excluded_title_patterns,
        accepted_papers=accepted_papers,
    )
    write_outputs(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



