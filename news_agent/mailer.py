from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html.parser import HTMLParser
import logging
import os
import re
import smtplib
import ssl
import textwrap
from typing import Iterable, List, Optional, Union

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_TIMEOUT_SECONDS = 30

_EMAIL_RE = re.compile(r"^[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"']+$")
_BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "hr", "section"}


class EmailDeliveryError(RuntimeError):
    """Raised when an email cannot be validated or delivered via SMTP."""


def _has_crlf(value: str) -> bool:
    return "\r" in value or "\n" in value


def _is_valid_email(addr: str) -> bool:
    if not addr or _has_crlf(addr):
        return False
    return bool(_EMAIL_RE.match(addr))


def parse_recipients(raw: Optional[Union[str, Iterable[str]]], *, strict: bool = False) -> List[str]:
    """Parses comma/semicolon-separated or iterable email lists, deduplicated in order."""
    if raw is None:
        return []
    tokens: List[str] = []
    if isinstance(raw, str):
        for piece in re.split(r"[;,]", raw):
            cleaned = piece.strip()
            if cleaned:
                tokens.append(cleaned)
    else:
        for item in raw:
            if item is None:
                continue
            for piece in re.split(r"[;,]", str(item)):
                cleaned = piece.strip()
                if cleaned:
                    tokens.append(cleaned)

    seen = set()
    parsed: List[str] = []
    for addr in tokens:
        if not _is_valid_email(addr):
            if strict:
                raise EmailDeliveryError("Invalid email address format in recipient configuration.")
            logging.warning("Skipping invalid email address entry.")
            continue
        lower = addr.lower()
        if lower not in seen:
            seen.add(lower)
            parsed.append(addr)
    return parsed


def clean_html_body(body: str) -> str:
    """Strips surrounding markdown code fences and normalizes indentation."""
    cleaned = (body or "").strip()
    cleaned = re.sub(r"^```[a-zA-Z0-9_-]*[ \t]*\r?\n?", "", cleaned)
    cleaned = re.sub(r"\r?\n?[ \t]*```$", "", cleaned)
    return textwrap.dedent(cleaned).strip()


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: List[str] = []

    def handle_starttag(self, tag, attrs):
        lower = tag.lower()
        if lower in {"script", "style"}:
            self._skip_depth += 1
        elif lower in _BLOCK_TAGS and self._skip_depth == 0:
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        lower = tag.lower()
        if lower in {"script", "style"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif lower in _BLOCK_TAGS and self._skip_depth == 0:
            self._chunks.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        lines = [line.strip() for line in "".join(self._chunks).splitlines()]
        return "\n".join(line for line in lines if line)


def _html_to_plaintext(html_body: str) -> str:
    parser = _TextExtractor()
    parser.feed(html_body or "")
    parser.close()
    return parser.get_text()


def _decode_smtp_error(err_value) -> str:
    if isinstance(err_value, bytes):
        return err_value.decode("utf-8", errors="replace").strip()
    return str(err_value).strip()


def _authenticate_smtp(server: smtplib.SMTP, sender_email: str, password: str) -> None:
    """Authenticates via single-shot AUTH PLAIN when advertised so 535 is never masked as EOF."""
    server.ehlo()
    auth_methods = server.esmtp_features.get("auth", "").upper().split()
    if "PLAIN" in auth_methods:
        server.auth(
            "PLAIN",
            lambda challenge=None: f"\0{sender_email}\0{password}",
            initial_response_ok=True,
        )
    else:
        server.login(sender_email, password)


def _resolve_envelope(
    sender_email: str,
    to_email: Optional[str],
    bcc_emails: Optional[Union[str, Iterable[str]]],
) -> tuple[str, List[str], bool]:
    """Resolves (header_to, envelope_recipients, is_override) with fail-closed override semantics."""
    override_raw = os.environ.get("TEST_RECIPIENT_OVERRIDE")
    if override_raw is not None:
        override_addrs = parse_recipients(override_raw, strict=True)
        if not override_addrs:
            raise EmailDeliveryError(
                "TEST_RECIPIENT_OVERRIDE is set but contains no valid email addresses (fail-closed)."
            )
        return override_addrs[0], override_addrs, True

    primary_candidates = parse_recipients(to_email if to_email is not None else sender_email, strict=True)
    if not primary_candidates:
        raise EmailDeliveryError("No valid primary recipient email address configured.")
    header_to = primary_candidates[0]

    bcc_list = parse_recipients(bcc_emails, strict=True) if bcc_emails else []
    seen = set()
    all_recipients: List[str] = []
    for addr in [*primary_candidates, *bcc_list]:
        lower = addr.lower()
        if lower not in seen:
            seen.add(lower)
            all_recipients.append(addr)

    return header_to, all_recipients, False


def send_email(
    user_email: str,
    user_password: str,
    subject: str,
    body: str,
    to_email: Optional[str] = None,
    bcc_emails: Optional[Union[str, Iterable[str]]] = None,
    is_html: bool = False,
    raise_on_error: bool = False,
) -> bool:
    """Sends an email using Gmail SMTP over SSL with fail-closed override and non-PII diagnostics."""

    def _fail(detail: str) -> bool:
        logging.error("Failed to send email: %s", detail)
        if raise_on_error:
            raise EmailDeliveryError(detail)
        return False

    sender_email = (user_email or "").strip()
    password = (user_password or "").strip()
    clean_subject = (subject or "").strip()

    if not sender_email or not password:
        return _fail("GMAIL_USER or GMAIL_PASSWORD is empty.")
    if not _is_valid_email(sender_email):
        return _fail("Invalid sender email address.")
    if not clean_subject or _has_crlf(clean_subject):
        return _fail("Subject is empty or contains invalid header newline characters.")

    cleaned_body = clean_html_body(body) if is_html else (body or "").strip()
    if not cleaned_body:
        return _fail("Email body is empty.")

    try:
        header_to, all_recipients, is_override = _resolve_envelope(
            sender_email=sender_email,
            to_email=to_email,
            bcc_emails=bcc_emails,
        )
    except EmailDeliveryError as e:
        return _fail(str(e))

    if is_override:
        logging.warning(
            "TEST_RECIPIENT_OVERRIDE activo: enviando SOLO a %d destinatario(s) de prueba.",
            len(all_recipients),
        )
    else:
        logging.info("Sending email to %d recipient(s)...", len(all_recipients))

    if is_html:
        msg = MIMEMultipart("alternative")
        msg["From"] = sender_email
        msg["To"] = header_to
        msg["Subject"] = clean_subject
        plain_fallback = _html_to_plaintext(cleaned_body) or clean_subject
        msg.attach(MIMEText(plain_fallback, "plain", "utf-8"))
        msg.attach(MIMEText(cleaned_body, "html", "utf-8"))
    else:
        msg = MIMEText(cleaned_body, "plain", "utf-8")
        msg["From"] = sender_email
        msg["To"] = header_to
        msg["Subject"] = clean_subject

    server = None
    sent_ok = False
    try:
        server = smtplib.SMTP_SSL(
            SMTP_HOST,
            SMTP_PORT,
            timeout=SMTP_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )
        _authenticate_smtp(server, sender_email, password)
        refused = server.send_message(msg, from_addr=sender_email, to_addrs=all_recipients)
        if refused:
            codes = sorted({entry[0] for entry in refused.values() if isinstance(entry, tuple) and entry})
            sent_ok = True  # Message was already accepted for the remaining recipients
            raise EmailDeliveryError(
                f"SMTP partial refusal ({len(refused)} recipient(s) rejected, codes={codes}; "
                "message delivered to remaining recipients; do not retry)."
            )
        sent_ok = True
        logging.info("Email sent successfully.")
        return True
    except smtplib.SMTPAuthenticationError as e:
        return _fail(f"SMTP auth error {e.smtp_code}: {_decode_smtp_error(e.smtp_error)}")
    except smtplib.SMTPRecipientsRefused as e:
        codes = sorted({entry[0] for entry in e.recipients.values() if isinstance(entry, tuple) and entry})
        return _fail(
            f"SMTP recipients refused ({len(e.recipients)} recipient(s) rejected, codes={codes})."
        )
    except smtplib.SMTPSenderRefused as e:
        return _fail(f"SMTP sender refused ({e.smtp_code}: {_decode_smtp_error(e.smtp_error)}).")
    except EmailDeliveryError as e:
        return _fail(str(e))
    except Exception as e:
        return _fail(f"{type(e).__name__}: {e}")
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception as quit_err:
                if sent_ok:
                    logging.warning("Advertencia al cerrar sesión SMTP (QUIT): %s", quit_err)
                try:
                    server.close()
                except Exception:
                    pass
