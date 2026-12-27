"""Offline Google Identity tests using local test keys and PyJWT."""
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from api.routers import website_shop as site


@pytest.mark.asyncio
async def test_google_signing_key_rotation_and_claims(monkeypatch):
    keys = {kid: rsa.generate_private_key(public_exponent=65537, key_size=2048)
            for kid in ("first", "second")}
    calls = []

    def provider(request):
        assert str(request.url) == site._GOOGLE_CERTS_URL
        calls.append(request)
        kid = "first" if len(calls) == 1 else "second"
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(keys[kid].public_key(), as_dict=True)
        return httpx.Response(200, headers={"Cache-Control": "public, max-age=120", "Age": "10"},
                              json={"keys": [dict(jwk, kid=kid)]})

    def token(kid, **extra):
        now = int(time.time())
        claims = dict(iss="https://accounts.google.com", aud="shop", sub="buyer", iat=now,
                      exp=now + 300, email_verified=True, email="buyer@example.org")
        return jwt.encode({**claims, **extra}, keys[kid], algorithm="RS256", headers={"kid": kid})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(provider), **kw))
    monkeypatch.setattr(site, "_google_jwks", None)
    monkeypatch.setattr(site, "_google_jwks_until", 0)
    monkeypatch.setattr(site, "_google_refresh_after", 0)
    assert (await site._google_identity(token("first"), "shop"))["sub"] == "buyer"
    assert 0 < site._google_jwks_until - time.monotonic() <= 110
    for change in ({"aud": "other"}, {"azp": "other"}, {"iss": "wrong"}, {"exp": 0},
                   {"email_verified": False}, {"email_verified": "false"}):
        with pytest.raises(HTTPException) as failure:
            await site._google_identity(token("first", **change), "shop")
        assert failure.value.status_code == 401
    assert len(calls) == 1
    site._google_refresh_after = 0
    assert (await site._google_identity(token("second"), "shop"))["sub"] == "buyer"
    with pytest.raises(HTTPException):
        await site._google_identity(token("first"), "shop")
    assert len(calls) == 2


def test_google_cache_controls():
    assert site._google_cache_ttl({"cache-control": "no-store, max-age=90"}) == 0
    assert site._google_cache_ttl({"cache-control": "no-cache"}) == 0
    assert site._google_cache_ttl({"cache-control": "max-age=0"}) == 0
    assert site._google_cache_ttl({"cache-control": "max-age=30", "age": "9"}) == 21
