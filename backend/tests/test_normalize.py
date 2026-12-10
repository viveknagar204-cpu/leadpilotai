from app.services.normalize import (normalize_email, normalize_name, normalize_phone, parse_website)


def test_name_strips_legal_suffixes_and_punctuation():
    assert normalize_name("Sharma & Sons Pvt. Ltd.") == "sharma and sons"
    assert normalize_name("ABC Dental Clinic, LLC") == "abc dental clinic"


def test_phone_valid_and_invalid():
    assert normalize_phone("98765 43210", "IN") == "+919876543210"
    assert normalize_phone("(415) 555-2671", "US") == "+14155552671"
    assert normalize_phone("12345", "IN") is None
    assert normalize_phone("", "IN") is None


def test_email():
    assert normalize_email(" Info@ABC.com ") == "info@abc.com"
    assert normalize_email("not-an-email") is None


def test_website_parsing():
    assert parse_website("www.abc.com/contact")[:2] == ("https://www.abc.com/contact", "abc.com")
    assert parse_website("http://localhost:3000")[0] is None          # private host: rejected
    assert parse_website("http://192.168.1.5")[0] is None
    assert parse_website("not a url")[0] is None
    site, domain, platform, _ = parse_website("https://facebook.com/abcdental")
    assert (site, domain, platform) == (None, None, "facebook")      # social page is not a website
