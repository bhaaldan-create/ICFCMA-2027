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
    assert extracted["classification"] == "committee_acceptance"
    assert extracted["name_en"] == "Test Scholar"
    assert extracted["orcid"] == "0000-0002-1825-0097"
    draft = draft_thank_you(extracted, "Dr. Baha Aldan Abdulsattar Faraj")
    assert "0000-0002-1825-0097" in draft["body"]
    assert "Baha Aldan" in draft["body"]
    assert classify_email("Hello", "Just checking in") == "other"
