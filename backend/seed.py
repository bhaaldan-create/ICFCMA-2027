from __future__ import annotations

import os
import secrets
from pathlib import Path

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import CommitteeMember, ContentBlock, IntegrationState, Publisher, User
from backend.security import hash_password

SCIENTIFIC_SEED = [
    {
        "track": "management",
        "name_en": "Prof. Dr. Jan Oliver Schwarz",
        "name_ar": "أ.د. يان أوليفر شفارتس",
        "affiliation_en": "Bavarian Foresight-Institute, Technische Hochschule Ingolstadt",
        "affiliation_ar": "المعهد البافاري للاستشراف، جامعة إنغولشتات التقنية",
        "country_en": "Germany",
        "country_ar": "ألمانيا",
        "expertise_en": "Strategic foresight and trend analysis",
        "expertise_ar": "الاستشراف الاستراتيجي وتحليل الاتجاهات",
        "orcid": "0000-0002-2995-5308",
        "sort_order": 10,
    },
    {
        "track": "management",
        "name_en": "Asst. Prof. Dr. Basim Faisal Abd Naif",
        "name_ar": "أ.م.د. باسم فيصل عبد نايف",
        "affiliation_en": "University of Fallujah, College of Administration and Economics",
        "affiliation_ar": "جامعة الفلوجة، كلية الإدارة والاقتصاد",
        "country_en": "Iraq",
        "country_ar": "العراق",
        "expertise_en": "Strategic management and AI in decision-making",
        "expertise_ar": "الإدارة الاستراتيجية والذكاء الاصطناعي في صنع القرار",
        "orcid": "0009-0000-8769-3812",
        "sort_order": 20,
    },
    {
        "track": "economics",
        "name_en": "Prof. Ahmad Hussein Battal",
        "name_ar": "أ.د. أحمد حسين بتال",
        "affiliation_en": "College of Excellence for Business, University of Anbar",
        "affiliation_ar": "جامعة الأنبار، كلية التميز للأعمال",
        "country_en": "Iraq",
        "country_ar": "العراق",
        "expertise_en": "Monetary policy and econometrics",
        "expertise_ar": "السياسة النقدية والاقتصاد القياسي",
        "orcid": "0000-0002-8142-8484",
        "sort_order": 30,
    },
    {
        "track": "economics",
        "name_en": "Prof. Wisam Al-Anezi",
        "name_ar": "أ.د. وسام حسين علي العنيزي",
        "affiliation_en": "College of Administration and Economics, University of Anbar",
        "affiliation_ar": "جامعة الأنبار، كلية الإدارة والاقتصاد",
        "country_en": "Iraq",
        "country_ar": "العراق",
        "expertise_en": "Head of the Department of Economics",
        "expertise_ar": "رئيس قسم الاقتصاد",
        "orcid": "",
        "sort_order": 40,
    },
    {
        "track": "economics",
        "name_en": "Prof. M. Kabir Hassan",
        "name_ar": "أ.د. محمد كبير حسن",
        "affiliation_en": "LSU New Orleans",
        "affiliation_ar": "جامعة ولاية لويزيانا في نيو أورلينز",
        "country_en": "United States",
        "country_ar": "الولايات المتحدة",
        "expertise_en": "Financial economics and Islamic banking",
        "expertise_ar": "الاقتصاد المالي والمصارف الإسلامية",
        "orcid": "0000-0001-6274-3545",
        "sort_order": 50,
    },
    {
        "track": "economics",
        "name_en": "Dr. Muhammad Hassan Danish",
        "name_ar": "د. محمد حسن دانش",
        "affiliation_en": "University of Management and Technology, Lahore",
        "affiliation_ar": "جامعة الإدارة والتكنولوجيا في لاهور",
        "country_en": "Pakistan",
        "country_ar": "باكستان",
        "expertise_en": "Economics",
        "expertise_ar": "الاقتصاد",
        "orcid": "0000-0001-9031-3614",
        "sort_order": 60,
    },
    {
        "track": "economics",
        "name_en": "Prof. Dr. Hussain K. Hussain Alagele",
        "name_ar": "أ.د. حسين كاظم حسين",
        "affiliation_en": "Al-Nahrain University, College of Business Economics",
        "affiliation_ar": "جامعة النهرين، كلية اقتصاديات الأعمال",
        "country_en": "Iraq",
        "country_ar": "العراق",
        "expertise_en": "Banking economics and organizational behavior",
        "expertise_ar": "اقتصاديات المصارف والسلوك التنظيمي",
        "orcid": "0009-0006-4383-1690",
        "sort_order": 70,
    },
    {
        "track": "accounting",
        "name_en": "Dr. Hashem Al-Shurafat",
        "name_ar": "د. هاشم الشرفات",
        "affiliation_en": "The Hashemite University",
        "affiliation_ar": "الجامعة الهاشمية",
        "country_en": "Jordan",
        "country_ar": "الأردن",
        "expertise_en": "Forensic accounting and accounting information systems",
        "expertise_ar": "المحاسبة القضائية ونظم المعلومات المحاسبية",
        "orcid": "0000-0002-9514-3826",
        "sort_order": 80,
    },
    {
        "track": "accounting",
        "name_en": "Prof. Zahirul Hoque",
        "name_ar": "أ.د. زاهيرول هوك",
        "affiliation_en": "RMIT University",
        "affiliation_ar": "جامعة RMIT",
        "country_en": "Australia",
        "country_ar": "أستراليا",
        "expertise_en": "Management and public sector accounting",
        "expertise_ar": "المحاسبة الإدارية ومحاسبة القطاع العام",
        "role_note_en": "Advisory member only",
        "role_note_ar": "عضو استشاري فقط",
        "orcid": "0000-0002-8680-8523",
        "sort_order": 90,
    },
]

ORGANIZING_SEED = [
    {
        "track": "",
        "name_en": "Dr. Baha Aldan Abdulsattar Faraj",
        "name_ar": "د. بهاء الدين عبد الستار فرج",
        "affiliation_en": "College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq",
        "affiliation_ar": "كلية العلوم الإدارية والمالية، جامعة المعارف، الرمادي، العراق",
        "country_en": "Iraq",
        "country_ar": "العراق",
        "expertise_en": "Organizing committee member",
        "expertise_ar": "عضو اللجنة المنظمة",
        "orcid": "",
        "sort_order": 10,
    }
]

CONTENT_SEED = [
    ("hero_title", "en", "Conference title", "From Application to Impact: Managerial and Financial Innovation in the Age of Artificial Intelligence and the Digital Economy"),
    ("hero_title", "ar", "عنوان المؤتمر", "من التطبيق إلى الأثر: الابتكار الإداري والمالي في عصر الذكاء الاصطناعي والاقتصاد الرقمي"),
    ("hero_lead", "en", "Hero introduction", "Original research on how institutions can anticipate economic uncertainty, digital transformation, and changes in governance and reporting."),
    ("hero_lead", "ar", "مقدمة الواجهة", "بحوث أصيلة عن قدرة المؤسسات على استباق عدم اليقين الاقتصادي والتحول الرقمي والتغيرات في الحوكمة والإفصاح."),
    ("conference_dates", "en", "Conference dates", "Mid-November 2027 (tentative)"),
    ("conference_dates", "ar", "موعد المؤتمر", "منتصف تشرين الثاني 2027 (مبدئياً)"),
    ("conference_venue", "en", "Conference venue", "University of Al-Maarif, Ramadi, Iraq"),
    ("conference_venue", "ar", "مكان المؤتمر", "جامعة المعارف، الرمادي، العراق"),
    ("about_heading", "en", "About heading", "About the conference"),
    ("about_heading", "ar", "عنوان النبذة", "عن المؤتمر"),
    ("about_p1", "en", "About paragraph 1", "ICFCMA 2027 brings together researchers and practitioners in economics and finance, management, and accounting. They will discuss one question: how can institutions anticipate change and prepare for it?"),
    ("about_p1", "ar", "الفقرة الأولى من النبذة", "يجمع المؤتمر الباحثين والممارسين في الاقتصاد والمالية والإدارة والمحاسبة حول سؤال واحد: كيف تستبق المؤسسات التغيير وتستعد له؟"),
    ("about_p2", "en", "About paragraph 2", "The conference is organized by the College of Administrative and Financial Sciences at the University of Al-Maarif. This is its first edition."),
    ("about_p2", "ar", "الفقرة الثانية من النبذة", "تنظم المؤتمر كلية العلوم الإدارية والمالية في جامعة المعارف، وهذه دورته الأولى."),
    ("submission_status", "en", "Submission status", "Submissions are not open yet."),
    ("submission_status", "ar", "حالة التقديم", "لم يُفتح التقديم بعد."),
    ("submission_detail", "en", "Submission detail", "The conference submission link will appear here when submissions open. You can prepare your account and read the instructions now."),
    ("submission_detail", "ar", "تفاصيل التقديم", "سننشر رابط رفع البحوث الخاص بالمؤتمر هنا عند فتح التقديم. يمكنك الآن تجهيز حسابك وقراءة التعليمات."),
    ("venue_heading", "en", "Venue heading", "Venue and travel"),
    ("venue_heading", "ar", "عنوان المكان", "مكان المؤتمر والسفر"),
    ("venue_p1", "en", "Venue paragraph 1", "The conference will be held at the University of Al-Maarif in Ramadi, Al-Anbar Governorate, Iraq. The university was founded in 1993 as Al-Maarif University College and attained university status in 2024."),
    ("venue_p1", "ar", "الفقرة الأولى عن المكان", "يُعقد المؤتمر في جامعة المعارف في الرمادي، محافظة الأنبار، العراق. تأسست الجامعة عام 1993 باسم كلية المعارف الجامعة، وأصبحت جامعة عام 2024."),
    ("venue_p2", "en", "Venue paragraph 2", "Directions, accommodation options, and visa guidance for international participants will be added after the conference arrangements are approved."),
    ("venue_p2", "ar", "الفقرة الثانية عن المكان", "ستُضاف معلومات الوصول وخيارات الإقامة وإرشادات التأشيرة للمشاركين الدوليين بعد اعتماد ترتيبات المؤتمر."),
    ("contact_name", "en", "Contact name", "Dr. Baha Aldan Abdulsattar Faraj"),
    ("contact_name", "ar", "اسم جهة التواصل", "د. بهاء الدين عبد الستار فرج"),
    ("contact_role", "en", "Contact role", "Organizing committee member"),
    ("contact_role", "ar", "صفة جهة التواصل", "عضو اللجنة المنظمة"),
    ("contact_affiliation", "en", "Contact affiliation", "College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq"),
    ("contact_affiliation", "ar", "انتماء جهة التواصل", "كلية العلوم الإدارية والمالية، جامعة المعارف، الرمادي، العراق"),
    ("contact_email", "en", "Contact email", "Bha.aldan@uoa.edu.iq"),
    ("contact_email", "ar", "البريد الإلكتروني", "Bha.aldan@uoa.edu.iq"),
]


def ensure_site_content(db: Session) -> int:
    created = 0
    for key, lang, title, body in CONTENT_SEED:
        row = db.query(ContentBlock).filter_by(key=key, lang=lang).first()
        if row:
            continue
        db.add(ContentBlock(key=key, lang=lang, title=title, body=body, published=True))
        created += 1
    if created:
        db.commit()
    return created


def seed_if_needed(db: Session) -> dict:
    created = {"admin": False, "committees": 0, "content": 0}
    settings = get_settings()

    if db.query(User).count() == 0:
        password = settings.icfcma_bootstrap_admin_password or os.environ.get("ICFCMA_BOOTSTRAP_ADMIN_PASSWORD", "")
        generated = False
        if not password:
            password = secrets.token_urlsafe(12)
            generated = True
        admin = User(
            email=settings.icfcma_bootstrap_admin_email.lower(),
            full_name="Conference Administrator",
            password_hash=hash_password(password),
            role="admin",
        )
        db.add(admin)
        db.commit()
        created["admin"] = True
        if generated:
            note = settings.data_dir / "bootstrap-admin.txt"
            note.write_text(
                "One-time bootstrap administrator credentials. Change the password after first login.\n"
                f"email: {admin.email}\n"
                f"password: {password}\n",
                encoding="utf-8",
            )

    if db.query(CommitteeMember).count() == 0:
        for row in SCIENTIFIC_SEED:
            db.add(CommitteeMember(committee_type="scientific", published=True, **row))
            created["committees"] += 1
        for row in ORGANIZING_SEED:
            db.add(CommitteeMember(committee_type="organizing", published=True, **row))
            created["committees"] += 1
        db.commit()

    created["content"] += ensure_site_content(db)

    if db.query(Publisher).count() == 0:
        db.add(
            Publisher(
                name="Publisher to be confirmed",
                status="unconfirmed",
                notes="Publication arrangements will be announced only after written confirmation from the publisher.",
                written_confirmation=False,
            )
        )
        db.commit()

    from backend.services.automation import ensure_defaults

    ensure_defaults(db)

    for name in ["gmail", "edas", "scopus", "orcid", "crossref", "ollama", "mcp"]:
        if not db.query(IntegrationState).filter_by(name=name).first():
            db.add(IntegrationState(name=name, configured=False, last_status="never_checked"))
    db.commit()
    return created
