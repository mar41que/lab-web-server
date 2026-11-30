import secrets
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Lock
from time import monotonic
from uuid import uuid4

import jwt
from dotenv import load_dotenv
from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()
DUMMY_HASH = password_hash.hash(secrets.token_urlsafe(32))
COOKIE = "lab_session"
load_dotenv()


def token_digest(token):
    return sha256(token.encode()).hexdigest()


def issue_token(user_id, secret, ttl):
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=ttl)
    jti = str(uuid4())
    token = jwt.encode(
        {
            "sub": str(user_id),
            "jti": jti,
            "iat": now,
            "exp": expires,
            "iss": "lab-web-app",
            "aud": "lab-web-app",
        },
        secret,
        algorithm="HS256",
    )
    return token, jti, expires


def decode_token(token, secret):
    if not token or len(token) > 4096:
        return None
    try:
        return jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer="lab-web-app",
            audience="lab-web-app",
            options={"require": ["sub", "jti", "iat", "exp", "iss", "aud"]},
        )
    except jwt.InvalidTokenError:
        return None


class RateLimiter:
    """Sliding window, one process. Rejected requests do not extend the window."""

    def __init__(self, limit=20, seconds=60, clock=monotonic):
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self.buckets = defaultdict(deque)
        self.lock = Lock()

    def allow(self, key):
        with self.lock:
            now = self.clock()
            for k in list(self.buckets):
                q = self.buckets[k]
                while q and q[0] <= now - self.seconds:
                    q.popleft()
                if not q:
                    del self.buckets[k]
            if key not in self.buckets and len(self.buckets) >= 10000:
                return False
            q = self.buckets[key]
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True
