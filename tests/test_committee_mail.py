from backend.services.committee_mail import classify_email, draft_thank_you, extract_committee_member


SAMPLE = """
Name: Test Scholar
Affiliation: University of Example
Country: Iraq
Track: management
ORCID: 0000-0002-1825-0097
Email: scholar@example.com
I accept the invitation to join the scientific committee.
"""


def test_extract_classify_and_draft_thank_you():
    extracted = extract_committee_member("Committee acceptance", SAMPLE)
    assert extracted["classification"] == "committee_membership_accepted"
    assert extracted["name_en"] == "Test Scholar"
    assert extracted["orcid"] == "0000-0002-1825-0097"
    draft = draft_thank_you(extracted, "Dr. Baha Aldan Abdulsattar Faraj")
    assert draft["status"] == "missing_official_template"
    assert draft["body"] == ""
    assert classify_email("Hello", "Just checking in") == "other"
    assert classify_email("Re: invitation", "I accept the invitation to join the scientific committee.") == "committee_membership_accepted"
    assert classify_email("رد", "أوافق على التحكيم فقط") == "review_only_accepted"
    assert classify_email("رد", "أوافق على العضوية والتحكيم") == "membership_and_review_accepted"
    assert classify_email("رد", "أعتذر عن المشاركة") == "declined"
    assert classify_email("رد", "الموافقة مشروطة بتعديل الموعد") == "conditional_acceptance"
    assert classify_email("رد", "هل يمكن نشر اسمي على الموقع؟ أوافق على نشر الاسم") == "publication_consent_granted"
    assert classify_email("رد", "لا أوافق على نشر الاسم") == "publication_consent_denied"
    assert classify_email("رد", "نعم موافق") == "unclear"
