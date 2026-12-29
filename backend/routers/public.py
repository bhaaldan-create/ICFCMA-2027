from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import CommitteeMember, ContentBlock
from backend.seed import ensure_site_content

router = APIRouter(prefix="/api/public", tags=["public"])

TRACKS = {
    "management": {"en": "Management Sciences", "ar": "العلوم الإدارية"},
    "economics": {"en": "Economics and Finance", "ar": "العلوم الاقتصادية والمالية"},
    "accounting": {"en": "Accounting Sciences", "ar": "العلوم المحاسبية"},
    "interdisciplinary": {"en": "Interdisciplinary Research", "ar": "المحور التكاملي"},
    "technical": {"en": "Technical Research", "ar": "المسار التقني"},
}


@router.get("/health")
def health():
    return {"ok": True, "service": "ICFCMA-2027"}


@router.get("/committees")
def public_committees(
    lang: str = Query("en"),
    committee_type: str = Query("scientific"),
    db: Session = Depends(get_db),
):
    lang = "ar" if lang == "ar" else "en"
    rows = (
        db.query(CommitteeMember)
        .filter_by(committee_type=committee_type, published=True)
        .order_by(CommitteeMember.sort_order, CommitteeMember.id)
        .all()
    )
    members = []
    for row in rows:
        members.append(
            {
                "id": row.id,
                "track": row.track,
                "track_label": TRACKS.get(row.track, {}).get(lang, row.track),
                "name": row.name_ar if lang == "ar" and row.name_ar else row.name_en,
                "name_en": row.name_en,
                "affiliation": row.affiliation_ar if lang == "ar" and row.affiliation_ar else row.affiliation_en,
                "country": row.country_ar if lang == "ar" and row.country_ar else row.country_en,
                "expertise": row.expertise_ar if lang == "ar" and row.expertise_ar else row.expertise_en,
                "role_note": row.role_note_ar if lang == "ar" and row.role_note_ar else row.role_note_en,
                "orcid": row.orcid,
            }
        )
    return {"lang": lang, "committee_type": committee_type, "members": members, "tracks": TRACKS}


@router.get("/content")
def public_content(lang: str = Query("en"), db: Session = Depends(get_db)):
    lang = "ar" if lang == "ar" else "en"
    ensure_site_content(db)
    rows = db.query(ContentBlock).filter_by(lang=lang, published=True).all()
    return {"lang": lang, "blocks": {row.key: {"title": row.title, "body": row.body} for row in rows}}
