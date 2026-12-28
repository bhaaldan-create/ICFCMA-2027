from __future__ import annotations

from backend.models import CommitteeMember, ContentBlock, IntegrityReport, Publisher, Review, Submission, User


def user_admin(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "orcid": user.orcid,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def committee_dict(row: CommitteeMember) -> dict:
    return {
        "id": row.id,
        "committee_type": row.committee_type,
        "track": row.track,
        "name_en": row.name_en,
        "name_ar": row.name_ar,
        "affiliation_en": row.affiliation_en,
        "affiliation_ar": row.affiliation_ar,
        "country_en": row.country_en,
        "country_ar": row.country_ar,
        "expertise_en": row.expertise_en,
        "expertise_ar": row.expertise_ar,
        "orcid": row.orcid,
        "role_note_en": row.role_note_en,
        "role_note_ar": row.role_note_ar,
        "published": row.published,
        "sort_order": row.sort_order,
        "email": row.email,
        "academic_rank": row.academic_rank,
        "given_name": row.given_name,
        "surname": row.surname,
        "scopus_id": row.scopus_id,
        "acceptance_status": row.acceptance_status,
        "acceptance_evidence": row.acceptance_evidence,
        "publication_consent": row.publication_consent,
        "reviewer_capacity": row.reviewer_capacity,
        "edas_status": row.edas_status,
        "thank_you_status": row.thank_you_status,
        "source_notes": row.source_notes,
        "participation_role": row.participation_role,
        "invitation_date": row.invitation_date,
        "college": row.college,
        "department": row.department,
        "scopus_documents": row.scopus_documents,
        "h_index": row.h_index,
        "citations": row.citations,
        "openalex_works": row.openalex_works,
        "metrics_source": row.metrics_source,
        "metrics_checked_on": row.metrics_checked_on,
    }


def content_dict(row: ContentBlock) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "lang": row.lang,
        "title": row.title,
        "body": row.body,
        "published": row.published,
    }


def submission_dict(row: Submission, include_text: bool = False, hide_authors: bool = False) -> dict:
    data = {
        "id": row.id,
        "code": row.code,
        "title": row.title,
        "abstract": row.abstract,
        "keywords": row.keywords,
        "track": row.track,
        "language": row.language,
        "status": row.status,
        "submitter_id": row.submitter_id,
        "doi": row.doi,
        "edas_paper_id": row.edas_paper_id,
        "funding": row.funding,
        "conflicts": row.conflicts,
        "ai_disclosure": row.ai_disclosure,
        "decision_note": row.decision_note,
        "has_manuscript": bool(row.manuscript_path),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if include_text:
        data["extracted_text"] = row.extracted_text
    if not hide_authors:
        data["authors"] = [
            {
                "full_name": a.full_name,
                "email": a.email,
                "affiliation": a.affiliation,
                "orcid": a.orcid,
                "is_corresponding": a.is_corresponding,
            }
            for a in row.authors
        ]
    return data


def review_dict(row: Review, hide_reviewer: bool = False) -> dict:
    data = {
        "id": row.id,
        "submission_id": row.submission_id,
        "status": row.status,
        "originality": row.originality,
        "methodology": row.methodology,
        "relevance": row.relevance,
        "clarity": row.clarity,
        "ethics": row.ethics,
        "recommendation": row.recommendation,
        "comments_authors": row.comments_authors,
        "comments_chairs": row.comments_chairs,
        "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
    }
    if not hide_reviewer:
        data["reviewer_id"] = row.reviewer_id
        data["reviewer_email"] = row.reviewer.email if row.reviewer else ""
    return data


def integrity_dict(row: IntegrityReport) -> dict:
    return {
        "id": row.id,
        "submission_id": row.submission_id,
        "method": row.method,
        "max_similarity": row.max_similarity,
        "compared_count": row.compared_count,
        "details_json": row.details_json,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def publisher_dict(row: Publisher) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "contact_email": row.contact_email,
        "website": row.website,
        "status": row.status,
        "notes": row.notes,
        "written_confirmation": row.written_confirmation,
        "series_or_journal": row.series_or_journal,
        "contact_person": row.contact_person,
        "submission_date": row.submission_date,
        "response_date": row.response_date,
        "requirements": row.requirements,
        "estimated_costs": row.estimated_costs,
        "indexing_evidence": row.indexing_evidence,
        "contract_status": row.contract_status,
        "next_action": row.next_action,
    }
