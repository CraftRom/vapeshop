"""Блог сайту ELFAR: редагування в панелі й публічне читання (за зразком ACCORD).

Версія статті захищає від тихого перезапису двома редакторами; колишні
адреси резервуються в blog_slugs, тож старі посилання не ведуть на чужу
статтю.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from api.auth import Principal, require_admin
from shop import models as m, security_log
from shop.repo.base import Repository
from shop.repo.factory import get_repo

admin = APIRouter(dependencies=[Depends(require_admin)])
async def blog_enabled(repo: Repository = Depends(get_repo)) -> None:
    """Вимкнений у налаштуваннях блог для сайту не існує: 404 без підказок."""
    from shop.services.shop_settings import get_shop_settings
    if not getattr(await get_shop_settings(repo), "blog_enabled", True):
        raise HTTPException(404, "Блог вимкнено")


public = APIRouter(dependencies=[Depends(blog_enabled)])
Status = r"^(draft|published|archived)$"


def now():
    return datetime.now(timezone.utc)


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if isinstance(value, datetime) and value.tzinfo is None else value


class PostIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    slug: str = Field("", max_length=180)
    excerpt: str = Field("", max_length=500)
    rubric: str = Field("", max_length=60)
    body: str = Field("", max_length=100_000)
    cover_url: str = Field("", max_length=512, pattern=r"^$|^/media/(?:(?:products|categories|blog|broadcasts|promo|site|other)/)?[A-Za-z0-9._-]+$|^https://")
    cover_alt: str = Field("", max_length=200)
    author_name: str = Field("Редакція Vaporka", min_length=1, max_length=120)
    status: str = Field("draft", pattern=Status)
    seo_title: str = Field("", max_length=120)
    seo_description: str = Field("", max_length=300)
    focus_keyword: str = Field("", max_length=80)
    noindex: bool = False
    published_at: datetime | None = None

    @field_validator("title", "excerpt", "rubric", "author_name", "seo_title", "seo_description", "cover_alt",
                     "focus_keyword")
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(str(value or "").split())


class PostUpdate(PostIn):
    version: int = Field(ge=1)


def _card(post) -> dict:
    return {
        "id": post.id, "slug": post.slug, "title": post.title, "excerpt": post.excerpt,
        "rubric": post.rubric, "cover_url": post.cover_url, "cover_alt": post.cover_alt,
        "author_name": post.author_name, "published_at": _aware(post.published_at),
        "reading_minutes": max(1, math.ceil(len((post.body or "").split()) / 200)),
    }


def _full(post) -> dict:
    return {**_card(post), "body": post.body, "seo_title": post.seo_title or post.title,
            "seo_description": post.seo_description or post.excerpt,
            "updated_at": _aware(post.updated_at)}


def _admin(post) -> dict:
    return {**_full(post), "status": post.status, "version": post.version,
            "seo_title": post.seo_title, "seo_description": post.seo_description,
            "focus_keyword": post.focus_keyword, "noindex": post.noindex,
            "created_by": post.created_by, "updated_by": post.updated_by}


def visible_post():
    return (m.BlogPost.status == "published", m.BlogPost.published_at <= now())


def _like(q: str) -> str:
    return "%" + q.strip().casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _search(q: str):
    term = _like(q)
    return func.lower(m.BlogPost.title + " " + m.BlogPost.excerpt + " " + m.BlogPost.rubric).like(term, escape="\\")


async def get_post(repo, post_id=None, slug=None, published=False):
    query = select(m.BlogPost)
    if slug is not None:
        query = query.join(m.BlogSlug, m.BlogSlug.post_id == m.BlogPost.id).where(m.BlogSlug.slug == slug)
    else:
        query = query.where(m.BlogPost.id == post_id)
    if published:
        query = query.where(*visible_post())
    post = await repo.s.scalar(query)
    if post is None:
        raise HTTPException(404, "Публікацію не знайдено")
    return post


def slug_for(title: str, supplied: str) -> str:
    slug = (supplied or title).strip().casefold()
    slug = re.sub(r"[^a-z0-9а-яіїєґ]+", "-", slug).strip("-")
    if not slug or len(slug) > 180:
        raise HTTPException(422, "Задайте коротку адресу статті літерами й цифрами")
    return slug


def post_values(data: PostIn) -> dict:
    values = data.model_dump(exclude={"version"})
    values["slug"] = slug_for(data.title, data.slug)
    if data.status == "published":
        if len(data.body.strip()) < 20:
            raise HTTPException(422, "Перед публікацією додайте текст статті")
        values["published_at"] = data.published_at or now()
    return values


def _path(post) -> str:
    from shop.services.seo import post_path
    return post_path(post)


async def announce(repo, post, *old_paths: str) -> None:
    """Скинути кеш sitemap/RSS і повідомити IndexNow про видиму статтю.

    Колишня адреса (перейменування, видалення) теж іде в IndexNow: пошуковик
    перевірить її й побачить переадресацію чи 404 раніше, ніж за тижні.
    """
    from shop.services import seo
    paths = list(old_paths)
    if post is not None:
        at = _aware(post.published_at)
        live = post.status == "published" and at is not None and at <= now()
        if live and not post.noindex:
            paths.append(_path(post))
    await seo.announce(repo, *(paths and [*paths, "/blog"]))


async def reserve_slug(repo, slug, post_id):
    existing = await repo.s.get(m.BlogSlug, slug)
    if existing and existing.post_id != post_id:
        raise HTTPException(409, "Ця адреса вже належить іншій статті")
    if not existing:
        repo.s.add(m.BlogSlug(slug=slug, post_id=post_id))


# ------------------------------------------------------------- публічно


@public.get("")
async def posts(response: Response, q: str = Query("", max_length=120),
                rubric: str = Query("", max_length=60),
                limit: int = Query(12, ge=1, le=30), offset: int = Query(0, ge=0),
                repo: Repository = Depends(get_repo)):
    filters = [*visible_post()]
    if q.strip():
        filters.append(_search(q))
    if rubric.strip():
        filters.append(m.BlogPost.rubric == rubric.strip())
    total = await repo.s.scalar(select(func.count()).select_from(m.BlogPost).where(*filters))
    rows = (await repo.s.scalars(select(m.BlogPost).where(*filters).order_by(
        m.BlogPost.published_at.desc(), m.BlogPost.id.desc()).limit(limit).offset(offset))).all()
    rubrics = [r for (r,) in (await repo.s.execute(
        select(m.BlogPost.rubric).where(*visible_post(), m.BlogPost.rubric != "")
        .group_by(m.BlogPost.rubric).order_by(m.BlogPost.rubric))).all()]
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"items": [_card(p) for p in rows], "total": total or 0, "limit": limit,
            "offset": offset, "rubrics": rubrics}


@public.get("/{slug}")
async def read_post(slug: str, response: Response, repo: Repository = Depends(get_repo)):
    post = await get_post(repo, slug=slug, published=True)
    related = (await repo.s.scalars(select(m.BlogPost).where(
        *visible_post(), m.BlogPost.id != post.id,
        *( [m.BlogPost.rubric == post.rubric] if post.rubric else [] ))
        .order_by(m.BlogPost.published_at.desc()).limit(3))).all()
    response.headers["Cache-Control"] = "public, max-age=60"
    # Стара адреса: сайт перенаправляє на чинну, щоб не плодити дублікатів.
    return {**_full(post), "canonical_slug": post.slug, "related": [_card(p) for p in related]}


# ------------------------------------------------------------- панель


async def _commit(repo):
    try:
        await repo.s.commit()
    except IntegrityError:
        await repo.s.rollback()
        raise HTTPException(409, "Ця адреса вже використана") from None


@admin.get("/posts")
async def admin_posts(q: str = Query("", max_length=120), status: str = Query("", pattern=r"^(|draft|published|archived)$"),
                      limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0),
                      repo: Repository = Depends(get_repo)):
    filters = []
    if status:
        filters.append(m.BlogPost.status == status)
    if q.strip():
        filters.append(_search(q))
    rows = (await repo.s.scalars(select(m.BlogPost).where(*filters).order_by(
        m.BlogPost.updated_at.desc(), m.BlogPost.id.desc()).offset(offset).limit(limit))).all()
    total = await repo.s.scalar(select(func.count()).select_from(m.BlogPost).where(*filters))
    # Список без тексту статті: редактор завантажує його лише при відкритті.
    return {"items": [{**_card(p), "status": p.status, "version": p.version,
                       "updated_at": _aware(p.updated_at), "updated_by": p.updated_by} for p in rows],
            "total": total or 0}


@admin.get("/posts/{post_id}")
async def admin_post(post_id: int, repo: Repository = Depends(get_repo)):
    return _admin(await get_post(repo, post_id))


@admin.post("/posts", status_code=201)
async def create_post(data: PostIn, who: Principal = Depends(require_admin), repo: Repository = Depends(get_repo)):
    post = m.BlogPost(**post_values(data), created_by=who.login, updated_by=who.login)
    repo.s.add(post)
    try:
        await repo.s.flush()
        await reserve_slug(repo, post.slug, post.id)
        await _commit(repo)
    except IntegrityError:
        await repo.s.rollback()
        raise HTTPException(409, "Ця адреса вже використана") from None
    except HTTPException:
        await repo.s.rollback()
        raise
    security_log.record("blog.post.created", actor=who.login, role=who.role.value, reason=str(post.id))
    await repo.s.refresh(post)
    await announce(repo, post)
    return _admin(post)


@admin.put("/posts/{post_id}")
async def update_post(post_id: int, data: PostUpdate, who: Principal = Depends(require_admin),
                      repo: Repository = Depends(get_repo)):
    # Колонки, а не обʼєкт: живий екземпляр у сесії не оновився б з RETURNING нижче.
    before = (await repo.s.execute(select(m.BlogPost.slug, m.BlogPost.status).where(m.BlogPost.id == post_id))).first()
    if before is None:
        raise HTTPException(404, "Публікацію не знайдено")
    old_path = _path(before) if before.status == "published" else ""
    values = post_values(data)
    try:
        result = await repo.s.execute(update(m.BlogPost).where(
            m.BlogPost.id == post_id, m.BlogPost.version == data.version
        ).values(**values, version=data.version + 1, updated_at=now(), updated_by=who.login)
            .returning(m.BlogPost).execution_options(synchronize_session=False))
        post = result.scalar_one_or_none()
        if post is None:
            raise HTTPException(409, "Статтю вже змінено. Збережіть свій текст і завантажте поточну версію.")
        await reserve_slug(repo, post.slug, post.id)
        await _commit(repo)
    except IntegrityError:
        await repo.s.rollback()
        raise HTTPException(409, "Ця адреса вже використана") from None
    except HTTPException:
        await repo.s.rollback()
        raise
    security_log.record("blog.post.changed", actor=who.login, role=who.role.value, reason=str(post_id))
    post = await get_post(repo, post_id)
    await announce(repo, post, *([old_path] if old_path and old_path != _path(post) else []))
    return _admin(post)


@admin.delete("/posts/{post_id}", status_code=204)
async def delete_post(post_id: int, who: Principal = Depends(require_admin), repo: Repository = Depends(get_repo)):
    post = await get_post(repo, post_id)
    old_path = _path(post) if post.status == "published" else ""
    await repo.s.execute(delete(m.BlogPost).where(m.BlogPost.id == post_id))
    await repo.s.commit()
    await announce(repo, None, *([old_path] if old_path else []))
    security_log.record("blog.post.deleted", actor=who.login, role=who.role.value, reason=str(post_id))
    return Response(status_code=204)
