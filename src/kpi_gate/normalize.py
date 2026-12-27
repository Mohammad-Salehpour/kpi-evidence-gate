"""Unrecognized cells remain strings."""

import re
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

import jdatetime

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬٪−", "01234567890123456789.,%-")
LETTERS = str.maketrans("يكى", "یکی")
NUMERIC = {"integer", "decimal"}
TEMPORAL = {"date", "datetime"}


def header(s):
    return re.sub(r"[​-‏﻿ـ\s]+", "", s.translate(LETTERS).casefold())


def sensitive(s):
    k = re.sub(r"[\W_]+", "", header(s))
    return any(
        x in k
        for x in (
            "nationalid",
            "nationalcode",
            "phone",
            "mobile",
            "email",
            "customerid",
            "contact",
            "iban",
            "shaba",
            "account",
            "card",
            "password",
            "passwd",
            "token",
            "secret",
            "ssn",
            "کدملی",
            "شمارهملی",
            "موبایل",
            "تلفن",
            "ایمیل",
            "رایانامه",
            "حساب",
            "کارت",
            "رمز",
            "گذرواژه",
            "شناسهمشتری",
            "کدمشتری",
            "توکن",
            "شبا",
            "تماس",
        )
    )


def blank(v):
    return v is None or isinstance(v, str) and not v.strip()


DAY = re.compile(r"(\d{4})([-/])(\d{1,2})\2(\d{1,2})([ T].+)?")
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d{1,3})?")


def numeric(s):
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
        if s.startswith(("+", "-")):
            return None
    pct = s.endswith("%")
    if pct:
        s = s[:-1].rstrip()
    if "," in s or " " in s:
        if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
            s = s.replace(",", "")
        elif re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+,\d+", s):
            s = s.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?", s):
            s = s.replace(" ", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?\d+,\d+", s):
            s = s.replace(",", ".")
        else:
            return None
    if not NUMBER.fullmatch(s):
        return None
    n = Decimal(s)
    if neg:
        n = n.copy_negate()
    return n / 100 if pct else n


@lru_cache(maxsize=8192)
def parse_text(raw):
    if raw.isascii() and raw.isdecimal():
        return "integer", Decimal(raw)
    s = raw.strip().translate(DIGITS).replace("\xa0", " ").replace("\u202f", " ")
    if s.casefold() in ("true", "false", "yes", "no", "بله", "خیر"):
        return "boolean", s.casefold() in ("true", "yes", "بله")
    if m := DAY.fullmatch(s):
        y, mo, d = map(int, m.group(1, 3, 4))
        try:
            dt = jdatetime.date(y, mo, d).togregorian() if 1200 <= y < 1600 else date(y, mo, d)
            if not m[5]:
                return "date", dt
            stamp = datetime.fromisoformat(dt.isoformat() + m[5])
            if stamp.tzinfo is None:
                return "datetime", stamp
        except (ValueError, OverflowError):
            pass
    if (n := numeric(s)) is not None:
        return ("integer" if n == n.to_integral_value() else "decimal"), n
    return "string", raw


def parse(v):
    if isinstance(v, str):
        return parse_text(v)
    if isinstance(v, datetime):
        return "datetime", v
    if isinstance(v, date):
        return "date", v
    if isinstance(v, bool):
        return "boolean", v
    return parse_text(str(v))


def identity(v):
    if blank(v):
        return None
    typ, p = parse(v)
    if typ == "datetime" and p.time() == datetime.min.time():
        return p.date().isoformat()
    if typ in TEMPORAL:
        return p.isoformat()
    return header(str(v).translate(DIGITS)) if isinstance(v, str) else str(p)


def compatible(expected, actual):
    return (
        expected == "string"
        or expected == actual
        or (expected == "decimal" and actual == "integer")
        or (expected == "date" and actual == "datetime")
    )


EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){3,7}(?:[ -]?[A-Z0-9]{1,3})?\b", re.I)
PHONE = re.compile(r"(?:\+98|0098|0)?9\d{9}")
CARD = re.compile(r"\d(?:[ -]?\d){15}")
TOKEN = re.compile(r"(?:sk|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{16,}", re.I)


def sensitive_value(v):
    """Return a privacy reason when a cell itself looks like an identifier.

    This is deliberately fail-safe for strong shapes. A ten-digit value is
    treated as an identifier only with a leading zero, so ordinary large KPI
    totals are not automatically redacted; users can still declare any column
    sensitive explicitly.
    """
    if blank(v):
        return None
    text = str(v).strip().translate(DIGITS)[:4096]
    compact = re.sub(r"[\s\-()]+", "", text)
    if EMAIL.search(text):
        return "email-shaped value"
    if IBAN.search(text):
        return "IBAN-shaped value"
    if TOKEN.search(text):
        return "token-shaped value"
    if PHONE.fullmatch(compact):
        return "phone-shaped value"
    if CARD.fullmatch(text.strip()):
        return "card-shaped value"
    if re.fullmatch(r"0\d{9}", compact):
        return "ten-digit identifier-shaped value"
    return None
