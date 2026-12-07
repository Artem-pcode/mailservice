import re
from datetime import datetime, timezone
from imap_tools import MailMessage

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

import html as _htmlmod

def _get_message_type(msg: MailMessage) -> str:
    return msg.headers.get("x-steam-message-type", ("",))[0]


def _dkim_passed(msg: MailMessage) -> bool:
    auth_results = str(msg.headers.get("authentication-results", ""))
    return "dkim=pass" in auth_results and "dmarc=pass" in auth_results


def find_recovery_code(messages: list[MailMessage]) -> dict | None:
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        if _get_message_type(msg) != "CAccountRecoveryCodeEmail":
            continue

        text = msg.text or msg.html or ""

        match = re.search(r'(?<!\S)([A-Z0-9]{5})(?!\S)', text)
        if match:
            code = match.group(1)
            if not re.search(r'https?://[^\s]*' + re.escape(code), text):
                return {
                    'code': code,
                    'date': msg.date,
                    'timestamp_ago': _get_time_ago(msg.date)
                }

    return None


def find_login_code(messages: list[MailMessage]) -> dict | None:
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        if _get_message_type(msg) not in ("CEmailSteamGuard_Web", "CEmailSteamGuard_Computer"):
            continue

        text = msg.text or msg.html or ""

        match = re.search(r'(?<!\S)([A-Z0-9]{5})(?!\S)', text)
        if match:
            code = match.group(1)
            if not re.search(r'https?://[^\s]*' + re.escape(code), text):
                return {
                    'code': code,
                    'date': msg.date,
                    'timestamp_ago': _get_time_ago(msg.date)
                }

    return None


def find_removal_link(messages: list[MailMessage]) -> dict | None:
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        if _get_message_type(msg) != "CSteamGuardRemovalConfirmation":
            continue

        text = msg.text or msg.html or ""

        # Ищем полную ссылку
        match = re.search(r'(https://store\.steampowered\.com/account/steamguarddisableverification\?[^\s\n]+)', text)
        if match:
            return {
                'link': match.group(1),
                'date': msg.date,
                'timestamp_ago': _get_time_ago(msg.date)
            }

    return None


def find_verification_link(messages: list[MailMessage]) -> dict | None:
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        if _get_message_type(msg) != "CAccountCreationEmailVerification":
            continue

        text = msg.text or msg.html or ""

        match = re.search(r'(https://store\.steampowered\.com/account/newaccountverification\?[^\s\n]+)', text)
        if match:
            return {
                'link': match.group(1),
                'date': msg.date,
                'timestamp_ago': _get_time_ago(msg.date)
            }

    return None


def find_all_recovery_codes(messages: list[MailMessage]) -> list[dict]:
    results = []
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        if "CAccountRecoveryCodeEmail" not in str(msg.headers):
            continue

        text = msg.text or msg.html or ""

        match = re.search(r'(?<!\S)([A-Z0-9]{5})(?!\S)', text)
        if match:
            code = match.group(1)
            if not re.search(r'https?://[^\s]*' + re.escape(code), text):
                results.append({
                    'code': code,
                    'date': msg.date,
                    'time_ago': _get_time_ago(msg.date)
                })

    results.sort(key=lambda x: x['date'], reverse=True)
    return results


def _get_time_ago(dt: datetime) -> str:
    if dt is None:
        return "неизвестно"

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    diff = now - dt

    seconds = int(diff.total_seconds())

    if seconds < 60:
        return f"{seconds} секунд назад"
    elif seconds < 3600:
        minutes = seconds // 60
        return f"{minutes} минут назад"
    elif seconds < 86400:
        hours = seconds // 3600
        return f"{hours} часов назад"
    else:
        days = seconds // 86400
        return f"{days} дней назад"


def get_current_steamguard_code(messages: list[MailMessage]) -> str | None:
    """
    Возвращает код SteamGuard (вход с нового устройства), только если он
    пришёл не позднее часа назад. Если самого свежего кода нет или он старше
    часа — считаем, что актуального кода сейчас нет, возвращаем None.
    """
    result = find_login_code(messages)
    if result is None:
        return None

    dt = result['date']
    if dt is None:
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    age_seconds = (now - dt).total_seconds()

    if age_seconds > 3600:
        return None

    return result['code']


_CODE_TYPES = {
    "CAccountRecoveryCodeEmail": "Код для смены почты или пароля",
    "CHelpRequestEmailValidation": "Код для обращения в службу поддержки",
    "CAuthenticatorAdd": "Код на добавление аутентификатора"
}

_TAG_RE = re.compile(r'<[a-zA-Z][^>]*>')
_WS_RE  = re.compile(r'[ \t\r\f\v]+')
_NL_RE  = re.compile(r'\n\s*\n+')


def _looks_like_html(s: str) -> bool:
    return bool(s) and bool(_TAG_RE.search(s))


def _html_to_text(html: str) -> str:
    """Универсально: HTML -> видимый текст (без DOCTYPE, script/style/href)."""
    if not html:
        return ""

    if BeautifulSoup is not None:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
    else:
        # Fallback без зависимостей
        cleaned = re.sub(r'(?is)<(script|style|noscript)[^>]*>.*?</\1>', ' ', html)
        cleaned = re.sub(r'(?is)<!DOCTYPE[^>]*>', ' ', cleaned)   # убирает XHTML из DOCTYPE
        cleaned = re.sub(r'(?is)<!--.*?-->', ' ', cleaned)
        cleaned = re.sub(r'(?is)<[^>]+>', '\n', cleaned)
        text = _htmlmod.unescape(cleaned)

    text = _WS_RE.sub(' ', text)
    text = _NL_RE.sub('\n', text)
    return text.strip()


def _extract_searchable_text(msg) -> str:
    """
    Берём text-часть, если она есть; иначе html → текст.
    Если text сам содержит разметку (бывает), тоже конвертим.
    """
    for candidate in (msg.text, msg.html):
        if not candidate or not candidate.strip():
            continue
        if _looks_like_html(candidate):
            return _html_to_text(candidate)
        return candidate
    return ""


def find_all_codes(messages: list) -> list[dict]:
    """
    Общий список кодов из писем Steam разных типов.
    Тип письма берётся из заголовка x-steam-message-type.
    """
    results = []
    for msg in messages:
        if "steampowered.com" not in msg.from_:
            continue
        if not _dkim_passed(msg):
            continue

        code_type = _CODE_TYPES.get(_get_message_type(msg))
        if code_type is None:
            continue

        text = _extract_searchable_text(msg)
        if not text:
            continue

        match = re.search(r'(?<!\S)([A-Z0-9]{5})(?!\S)', text)
        if match:
            code = match.group(1)
            # на всякий случай: код не должен быть частью ссылки в видимом тексте
            if not re.search(r'https?://[^\s]*' + re.escape(code), text):
                results.append({
                    'code': code,
                    'type': code_type,
                    'date': msg.date,
                    'time_ago': _get_time_ago(msg.date),
                })

    results.sort(
        key=lambda x: x['date'] or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return results