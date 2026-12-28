from fastapi.testclient import TestClient


def test_admin_defaults_to_arabic_and_serves_dictionary(client: TestClient):
    page = client.get("/admin")
    assert page.status_code == 200
    assert 'lang="ar"' in page.text
    assert 'dir="rtl"' in page.text
    assert "/static/i18n.js" in page.text
    assert 'data-lang-set="ar"' in page.text
    assert 'data-lang-set="en"' in page.text
    assert "العربية" in page.text
    dictionary = client.get("/static/i18n.js")
    assert dictionary.status_code == 200
    assert "وضع المسودات فقط" in dictionary.text
    assert "Automation Control Center" in dictionary.text
    assert "ربط حساب Gmail" in dictionary.text
    assert "اختبار الاتصال" in dictionary.text
    assert "إعادة المصادقة" in dictionary.text
    assert "قطع الاتصال" in dictionary.text
    assert "استيراد ملف JSON لعميل Google" in dictionary.text
    assert "الوصول إلى الوارد" in dictionary.text
    assert "صلاحية الإرسال" in dictionary.text
    assert "تحديث الرمز" in dictionary.text
    assert "الوصول إلى المرسل" in dictionary.text
    assert "نماذج المراسلات الرسمية" in dictionary.text
    assert "فحص شامل للنظام" in dictionary.text
    font = client.get("/static/fonts/cairo.css")
    assert font.status_code == 200
    assert "/static/fonts/cairo-1.woff2" in font.text


def test_portal_defaults_to_arabic(client: TestClient):
    page = client.get("/portal")
    assert page.status_code == 200
    assert 'lang="ar"' in page.text
    assert "بوابة الباحثين والمحكّمين" in page.text
    assert 'data-lang-set="ar"' in page.text
    assert 'data-lang-set="en"' in page.text
