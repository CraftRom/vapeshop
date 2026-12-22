"""Помилки, які знайшов фазинг API (schemathesis на Postgres): 500 замість 4xx."""
import json
import re
from decimal import Decimal
from pathlib import Path

import asyncpg.exceptions as pg
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from api.db_input_errors import is_input_error

BACKEND = Path(__file__).resolve().parents[1]


def test_nul_byte_in_text_is_input_error():
    # Postgres не зберігає \x00 у тексті; раніше будь-яка форма з ним давала 500.
    adapted = Exception("adapted")
    adapted.__cause__ = pg.CharacterNotInRepertoireError('invalid byte sequence for encoding "UTF8": 0x00')
    assert is_input_error(DBAPIError("INSERT", {}, adapted))


def test_bad_domain_in_query_is_422():
    from api.routers.landing_pages import _domain_param
    with pytest.raises(HTTPException) as caught:
        _domain_param("")
    assert caught.value.status_code == 422
    assert _domain_param("Promo.Example.com.") == "promo.example.com"


def test_cloudflare_token_must_be_ascii():
    # Токен іде в заголовок HTTP; кирилиця раніше падала UnicodeEncodeError → 500.
    from api.routers.landing_pages import CloudflareConfigIn
    with pytest.raises(ValidationError):
        CloudflareConfigIn(api_token="абвгдеєжзиіїйклмнопрст")
    assert CloudflareConfigIn(api_token="  " + "a" * 40 + " ").api_token.strip() == "a" * 40


def test_top_products_limit_must_be_positive():
    # LIMIT -1 доходив до Postgres і давав 500.
    from api.main import app
    params = app.openapi()["paths"]["/api/stats/top-products"]["get"]["parameters"]
    limit = next(p for p in params if p["name"] == "limit")["schema"]
    assert limit.get("minimum") == 1


def test_broadcast_segment_is_stored_as_json():
    # Сегмент «Топ покупці» з Decimal не серіалізувався в JSONB: редагування чернетки — 500.
    from api.schemas import SegmentIn
    segment = SegmentIn(type="top_spenders", min_total=Decimal("1500.50"))
    json.dumps(segment.model_dump(mode="json", exclude_none=True))
    source = (BACKEND / "api" / "routers" / "broadcasts.py").read_text("utf-8")
    calls = re.findall(r"segment\.model_dump\(([^)]*)\)", source)
    assert calls and all("mode='json'" in c or 'mode="json"' in c for c in calls), calls
