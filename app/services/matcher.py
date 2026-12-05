import re
from datetime import datetime, timezone
from imap_tools import MailMessage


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


def find_all_codes(messages: list[MailMessage]) -> list[dict]:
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

        text = msg.text or msg.html or ""

        match = re.search(r'(?<!\S)([A-Z0-9]{5})(?!\S)', text)
        if match:
            code = match.group(1)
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