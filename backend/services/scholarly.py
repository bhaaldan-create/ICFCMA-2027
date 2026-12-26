from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import IntegrationState

ORCID_RE = r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$"


def _record(db: Session, name: str, configured: bool, status: str, detail: str) -> None:
    row = db.query(IntegrationState).filter_by(name=name).first()
    if not row:
        row = IntegrationState(name=name)
        db.add(row)
    row.configured = configured
    row.last_status = status
    row.last_detail = detail[:2000]
    row.last_checked_at = datetime.now(timezone.utc)
    db.commit()


def lookup_orcid(orcid: str, db: Session | None = None) -> dict:
    orcid = orcid.strip()
    url = f"https://pub.orcid.org/v3.0/{quote(orcid)}"
    headers = {"Accept": "application/json"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            response = client.get(url)
        if response.status_code == 404:
            result = {"ok": False, "status": "not_found", "orcid": orcid, "http_status": 404}
        elif response.status_code >= 400:
            result = {
                "ok": False,
                "status": "error",
                "orcid": orcid,
                "http_status": response.status_code,
                "detail": response.text[:500],
            }
        else:
            payload = response.json()
            person = payload.get("person") or {}
            name = person.get("name") or {}
            given = ((name.get("given-names") or {}) or {}).get("value", "")
            family = ((name.get("family-name") or {}) or {}).get("value", "")
            result = {
                "ok": True,
                "status": "ok",
                "orcid": orcid,
                "http_status": response.status_code,
                "given_names": given,
                "family_name": family,
                "source": "https://pub.orcid.org",
            }
        if db is not None:
            _record(db, "orcid", True, result["status"], str(result)[:2000])
        return result
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "status": "error", "orcid": orcid, "detail": str(exc)}
        if db is not None:
            _record(db, "orcid", True, "error", str(exc))
        return result


def lookup_crossref(doi: str, db: Session | None = None) -> dict:
    doi = doi.strip().removeprefix("https://doi.org/")
    mailto = get_settings().crossref_mailto
    url = f"https://api.crossref.org/works/{quote(doi)}"
    headers = {"User-Agent": f"ICFCMA-2027 (mailto:{mailto})"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            response = client.get(url)
        if response.status_code == 404:
            result = {"ok": False, "status": "not_found", "doi": doi, "http_status": 404}
        elif response.status_code >= 400:
            result = {
                "ok": False,
                "status": "error",
                "doi": doi,
                "http_status": response.status_code,
                "detail": response.text[:500],
            }
        else:
            message = response.json().get("message") or {}
            result = {
                "ok": True,
                "status": "ok",
                "doi": doi,
                "http_status": response.status_code,
                "title": (message.get("title") or [""])[0],
                "publisher": message.get("publisher", ""),
                "issued": message.get("issued", {}),
                "source": "https://api.crossref.org",
            }
        if db is not None:
            _record(db, "crossref", True, result["status"], str(result)[:2000])
        return result
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "status": "error", "doi": doi, "detail": str(exc)}
        if db is not None:
            _record(db, "crossref", True, "error", str(exc))
        return result


def search_crossref_title(title: str, db: Session | None = None) -> dict:
    mailto = get_settings().crossref_mailto
    url = "https://api.crossref.org/works"
    headers = {"User-Agent": f"ICFCMA-2027 (mailto:{mailto})"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            response = client.get(url, params={"query.title": title, "rows": 5})
        if response.status_code >= 400:
            result = {"ok": False, "status": "error", "http_status": response.status_code, "detail": response.text[:500]}
        else:
            items = []
            for item in (response.json().get("message") or {}).get("items") or []:
                items.append(
                    {
                        "doi": item.get("DOI"),
                        "title": (item.get("title") or [""])[0],
                        "score": item.get("score"),
                    }
                )
            result = {"ok": True, "status": "ok", "query": title, "items": items, "source": "https://api.crossref.org"}
        if db is not None:
            _record(db, "crossref", True, result["status"], str(result)[:2000])
        return result
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "status": "error", "detail": str(exc)}
        if db is not None:
            _record(db, "crossref", True, "error", str(exc))
        return result


def lookup_scopus(query: str, db: Session | None = None) -> dict:
    api_key = get_settings().scopus_api_key.strip()
    if not api_key:
        result = {
            "ok": False,
            "status": "unconfigured",
            "detail": "SCOPUS_API_KEY is not set. No Scopus request was made.",
        }
        if db is not None:
            _record(db, "scopus", False, "unconfigured", result["detail"])
        return result
    url = "https://api.elsevier.com/content/search/scopus"
    headers = {"X-ELS-APIKey": api_key, "Accept": "application/json"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            response = client.get(url, params={"query": query, "count": 5})
        if response.status_code >= 400:
            result = {
                "ok": False,
                "status": "error",
                "http_status": response.status_code,
                "detail": response.text[:500],
            }
        else:
            payload = response.json()
            entries = ((payload.get("search-results") or {}).get("entry")) or []
            result = {
                "ok": True,
                "status": "ok",
                "http_status": response.status_code,
                "total": (payload.get("search-results") or {}).get("opensearch:totalResults"),
                "entries": [
                    {
                        "title": e.get("dc:title"),
                        "doi": e.get("prism:doi"),
                        "creator": e.get("dc:creator"),
                    }
                    for e in entries
                    if isinstance(e, dict) and "error" not in e
                ],
                "source": "https://api.elsevier.com/content/search/scopus",
            }
        if db is not None:
            _record(db, "scopus", True, result["status"], str(result)[:2000])
        return result
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "status": "error", "detail": str(exc)}
        if db is not None:
            _record(db, "scopus", True, "error", str(exc))
        return result
