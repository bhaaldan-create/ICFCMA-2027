from __future__ import annotations

import json
import re
from collections.abc import Iterable

from sqlalchemy.orm import Session

from backend.models import IntegrityReport, Submission

WORD_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [w.lower() for w in WORD_RE.findall(text or "")]


def shingles(tokens: list[str], size: int = 5) -> set[str]:
    if len(tokens) < size:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def screen_submission(db: Session, submission: Submission) -> IntegrityReport:
    source_tokens = tokenize(submission.extracted_text or f"{submission.title}\n{submission.abstract}")
    source = shingles(source_tokens)
    comparisons = []
    others: Iterable[Submission] = (
        db.query(Submission)
        .filter(Submission.id != submission.id, Submission.extracted_text != "")
        .all()
    )
    max_score = 0.0
    for other in others:
        score = jaccard(source, shingles(tokenize(other.extracted_text)))
        comparisons.append(
            {
                "submission_id": other.id,
                "code": other.code,
                "title": other.title,
                "similarity": round(score, 4),
            }
        )
        if score > max_score:
            max_score = score
    comparisons.sort(key=lambda row: row["similarity"], reverse=True)
    report = IntegrityReport(
        submission_id=submission.id,
        method="local_shingle_jaccard",
        max_similarity=round(max_score, 4),
        compared_count=len(comparisons),
        details_json=json.dumps(
            {
                "note": "Local similarity against manuscripts stored in this conference database. This is not a commercial plagiarism-service result.",
                "comparisons": comparisons[:20],
            },
            ensure_ascii=False,
        ),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
