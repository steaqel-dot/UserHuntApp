"""Telegram Mini App initData validation (core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app).

secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
hash       = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))
data_check_string = all fields except `hash`, sorted by key, "key=value" joined with "\\n".
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataError(Exception):
    pass


@dataclass
class TgUser:
    id: int
    first_name: str
    last_name: str | None
    username: str | None
    language_code: str | None
    photo_url: str | None


@dataclass
class InitData:
    user: TgUser
    auth_date: int
    start_param: str | None
    query_id: str | None


def sign(fields: dict[str, str], bot_token: str) -> str:
    dcs = '\n'.join(f'{k}={v}' for k, v in sorted(fields.items()))
    secret = hmac.new(b'WebAppData', bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()


def validate(raw: str, bot_token: str, max_age: int, now: float | None = None) -> InitData:
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
    except ValueError as e:
        raise InitDataError('malformed initData') from e
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InitDataError('duplicate keys')
    received = fields.pop('hash', None)
    if not received:
        raise InitDataError('hash missing')
    if not hmac.compare_digest(sign(fields, bot_token), received):
        raise InitDataError('bad signature')
    try:
        auth_date = int(fields.get('auth_date', '0'))
    except ValueError as e:
        raise InitDataError('bad auth_date') from e
    now = time.time() if now is None else now
    if auth_date <= 0 or now - auth_date > max_age:
        raise InitDataError('initData expired')
    if 'user' not in fields:
        raise InitDataError('user missing')
    try:
        u = json.loads(fields['user'])
        user = TgUser(
            id=int(u['id']),
            first_name=str(u.get('first_name') or '')[:128],
            last_name=u.get('last_name'),
            username=u.get('username'),
            language_code=u.get('language_code'),
            photo_url=u.get('photo_url'),
        )
    except (ValueError, KeyError, TypeError) as e:
        raise InitDataError('bad user field') from e
    return InitData(user=user, auth_date=auth_date, start_param=fields.get('start_param'), query_id=fields.get('query_id'))
