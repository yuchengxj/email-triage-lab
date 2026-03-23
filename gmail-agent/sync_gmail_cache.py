#!/usr/bin/env python3
from __future__ import annotations

import base64
import json
import re
import subprocess
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WRAPPER = ROOT / 'gws_wrapper.sh'
CACHE = ROOT / 'cache'
CACHE.mkdir(exist_ok=True)

MARKETING_PATTERNS = [
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"(?im)^\s*(view in browser|unsubscribe|privacy policy|manage preferences|download now|free download)\b.*$"),
    re.compile(r"(?im)^\s*(homepage|products|console|help)\s*$"),
    re.compile(r"(?im)^\s*[-*_]{2,}\s*$"),
]
CSS_LINE_PATTERNS = [
    re.compile(r"^[.#]?[a-zA-Z0-9_-]+\s*\{$"),
    re.compile(r"^[a-z-]+\s*:\s*[^:;]+;?$", re.IGNORECASE),
    re.compile(r"^@media\b", re.IGNORECASE),
    re.compile(r"^\}$"),
]


def clean_email_text(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"<https?://[^>]+>", " ", text)
    text = re.sub(r"\bhttps?://\S+", " ", text)
    text = re.sub(r"\bwww\.\S+", " ", text)
    text = re.sub(r"(?im)^>.*$", "", text)

    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if any(pattern.match(line) for pattern in MARKETING_PATTERNS):
            continue
        if any(pattern.match(line) for pattern in CSS_LINE_PATTERNS):
            continue
        if line.count('{') + line.count('}') >= 2:
            continue
        if len(line) > 180 and line.count(" ") < 4:
            continue
        if sum(ch in "<>[]{}|=_" for ch in line) > max(8, len(line) // 5):
            continue
        lines.append(line)

    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def looks_like_css_blob(text: str) -> bool:
    head = "\n".join(text.splitlines()[:40]).lower()
    css_signals = ["margin:", "padding:", "font-size:", "background-color:", "display:", "width:", "height:", "text-decoration:"]
    return sum(signal in head for signal in css_signals) >= 3


def is_marketing_like(text: str) -> bool:
    lower = text.lower()
    signals = ["unsubscribe", "view in browser", "privacy policy", "free download", "limited time", "sponsored"]
    hits = sum(1 for signal in signals if signal in lower)
    link_count = len(re.findall(r"https?://", text, flags=re.IGNORECASE))
    return hits >= 2 or link_count >= 8


def run_gws(*parts: str, params: dict | None = None) -> dict:
    cmd = [str(WRAPPER), *parts]
    if params is not None:
        cmd.extend(['--params', json.dumps(params, ensure_ascii=False)])
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    text = result.stdout.strip()
    if not text:
        return {}
    if not text.startswith('{') and not text.startswith('['):
        idxs = [i for i in (text.find('{'), text.find('[')) if i != -1]
        if idxs:
            text = text[min(idxs):].strip()
    return json.loads(text)


def header_map(headers: list[dict]) -> dict[str, str]:
    return {str(h.get('name', '')).lower(): str(h.get('value', '')) for h in headers}


def html_to_text(html: str) -> str:
    text = re.sub(r'<br\s*/?>', '\n', html, flags=re.I)
    text = re.sub(r'</p\s*>', '\n\n', text, flags=re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = unescape(text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def decode_body_data(data: str) -> str:
    padded = data + ('=' * ((-len(data)) % 4))
    return base64.urlsafe_b64decode(padded.encode()).decode('utf-8', errors='replace')


def extract_body_content(payload: dict) -> tuple[str | None, str]:
    body = payload.get('body', {}) or {}
    mime = str(payload.get('mimeType', '')).lower()
    if body.get('data'):
        decoded = decode_body_data(body['data'])
        if mime == 'text/html':
            return decoded, html_to_text(decoded)
        return None, decoded.strip()

    plain_texts: list[str] = []
    html_parts: list[str] = []
    other_texts: list[str] = []
    for part in payload.get('parts', []) or []:
        part_html, part_text = extract_body_content(part)
        if part_html:
            html_parts.append(part_html)
        if not part_text:
            continue
        part_mime = str(part.get('mimeType', '')).lower()
        if part_mime == 'text/plain':
            plain_texts.append(part_text)
        elif part_mime != 'text/html':
            other_texts.append(part_text)

    body_html = '\n<hr>\n'.join(html_parts).strip() or None
    if plain_texts:
        return body_html, '\n\n'.join(plain_texts)
    if html_parts:
        return body_html, '\n\n'.join(html_to_text(part) for part in html_parts if part)
    return body_html, '\n\n'.join(other_texts)


def build_detail(msg: dict) -> dict:
    headers = header_map(msg.get('payload', {}).get('headers', []))
    body_html, raw_body = extract_body_content(msg.get('payload', {}))
    raw_body = raw_body or msg.get('snippet', '')
    cleaned_body = clean_email_text(raw_body)
    cleaned_snippet = clean_email_text(msg.get('snippet', ''))
    if looks_like_css_blob(cleaned_body):
        cleaned_body = cleaned_snippet
    if is_marketing_like(raw_body) and cleaned_body:
        cleaned_body = cleaned_body[:1200]
    body_text_clean = cleaned_body or cleaned_snippet
    return {
        'id': msg.get('id', ''),
        'thread_id': msg.get('threadId', ''),
        'subject': headers.get('subject', '(No subject)'),
        'sender': headers.get('from', ''),
        'recipients': [p.strip() for p in headers.get('to', '').split(',') if p.strip()],
        'body_text': body_text_clean,
        'body_text_clean': body_text_clean,
        'body_html': body_html,
        'snippet': cleaned_snippet or msg.get('snippet', ''),
        'message_id_header': headers.get('message-id'),
        'references': headers.get('references'),
    }


def sync_inbox() -> None:
    listing = run_gws('gmail', 'users', 'messages', 'list', params={'userId': 'me', 'maxResults': 20, 'q': 'in:inbox -in:drafts'})
    summaries = []
    details = {}
    for item in listing.get('messages', []):
        msg = run_gws('gmail', 'users', 'messages', 'get', params={'userId': 'me', 'id': item['id'], 'format': 'full'})
        detail = build_detail(msg)
        summaries.append({
            'id': detail['id'],
            'thread_id': detail['thread_id'],
            'subject': detail['subject'],
            'sender': detail['sender'],
            'snippet': detail['snippet'],
        })
        details[detail['id']] = detail
    (CACHE / 'emails.json').write_text(json.dumps(summaries, ensure_ascii=False, indent=2))
    (CACHE / 'email_details.json').write_text(json.dumps(details, ensure_ascii=False, indent=2))
    print(f'Cached {len(summaries)} inbox emails to {CACHE}')


def sync_sent_history() -> None:
    listing = run_gws('gmail', 'users', 'messages', 'list', params={'userId': 'me', 'maxResults': 200, 'q': 'in:sent'})
    sent_history = []
    for item in listing.get('messages', []):
        msg = run_gws('gmail', 'users', 'messages', 'get', params={'userId': 'me', 'id': item['id'], 'format': 'full'})
        detail = build_detail(msg)
        sent_history.append({
            'id': detail['id'],
            'thread_id': detail['thread_id'],
            'subject': detail['subject'],
            'sender': detail['sender'],
            'recipients': detail['recipients'],
            'body_text': detail['body_text_clean'],
            'body_text_clean': detail['body_text_clean'],
            'snippet': detail['snippet'],
        })
    (CACHE / 'sent_history.json').write_text(json.dumps(sent_history, ensure_ascii=False, indent=2))
    print(f'Cached {len(sent_history)} sent emails to {CACHE / "sent_history.json"}')


def main() -> int:
    sync_inbox()
    sync_sent_history()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
