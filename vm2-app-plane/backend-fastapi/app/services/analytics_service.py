"""Secure server-side proxy for n8n AI Tanya Data/Suara webhooks and session history."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Literal
import uuid

from fastapi import HTTPException, status
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import UserScope
from app.services.shop_service import _serialize_row

logger = logging.getLogger(__name__)

MEMORY_WINDOW_PAIRS = 8
MEMORY_WINDOW_MESSAGES = 16
MAX_STORED_SESSION_MESSAGES = 100


def _extract_error_detail(resp: httpx.Response) -> str:
    """Extract a concise human-readable error message from an n8n error response."""
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            for key in ("jawaban", "message", "detail", "error"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    except ValueError:
        pass
    snippet = (resp.text or "").strip()[:200]
    return snippet or f"HTTP {resp.status_code}"


def resolve_owner_key(user_scope: UserScope) -> str:
    """Derive a stable private session owner key from the authenticated UserScope."""
    if user_scope.user_id is not None:
        return f"user:{int(user_scope.user_id)}"
    if user_scope.email:
        return f"email:{user_scope.email.strip().lower()}"
    return f"scope:{user_scope.scope}:{user_scope.branch_id}"


def _parse_messages_jsonb(value: Any) -> list[dict[str, Any]]:
    parsed = value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
    if not isinstance(parsed, list):
        return []
    return [dict(item) for item in parsed if isinstance(item, dict)]


def _derive_session_title(question: str) -> str:
    collapsed = " ".join((question or "").split())
    if not collapsed:
        return "Percakapan Baru"
    if len(collapsed) <= 72:
        return collapsed
    return collapsed[:69].rstrip() + "..."


def _serialize_session_detail(row: dict[str, Any]) -> dict[str, Any]:
    messages = _parse_messages_jsonb(row.get("messages"))
    return {
        "id": str(row["id"]),
        "title": str(row.get("title") or "Percakapan Baru"),
        "kanal": str(row.get("kanal") or "web"),
        "message_count": int(row.get("message_count") or len(messages)),
        "is_pinned": bool(row.get("is_pinned", False)),
        "messages": messages,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def create_session(
    db: AsyncSession,
    user_scope: UserScope,
    title: str | None = None,
) -> dict[str, Any]:
    """Create a new empty analytics chat session owned by the caller."""
    session_id = f"ses-{uuid.uuid4().hex[:16]}"
    owner_key = resolve_owner_key(user_scope)
    clean_title = (
        _derive_session_title(title)
        if title and title.strip()
        else "Percakapan Baru"
    )
    res = await db.execute(
        text(
            """
            INSERT INTO app.analytics_sessions (
                id, owner_key, user_id, user_email, kanal, title, messages, message_count
            )
            VALUES (
                :id, :owner_key, :user_id, :user_email, 'web', :title, '[]'::jsonb, 0
            )
            RETURNING id, owner_key, user_id, user_email, kanal, title, messages,
                      message_count, is_pinned, created_at, updated_at
            """
        ),
        {
            "id": session_id,
            "owner_key": owner_key,
            "user_id": user_scope.user_id,
            "user_email": (user_scope.email or "").strip().lower(),
            "title": clean_title,
        },
    )
    created = res.mappings().one()
    await db.commit()
    return _serialize_session_detail(dict(created))


async def list_sessions(
    db: AsyncSession,
    user_scope: UserScope,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """List analytics chat sessions belonging to the authenticated caller."""
    safe_limit = max(1, min(int(limit), 100))
    owner_key = resolve_owner_key(user_scope)
    res = await db.execute(
        text(
            """
            SELECT id, title, kanal, messages, message_count, is_pinned, created_at, updated_at
            FROM app.analytics_sessions
            WHERE owner_key = :owner_key
            ORDER BY is_pinned DESC, updated_at DESC, created_at DESC
            LIMIT :limit
            """
        ),
        {"owner_key": owner_key, "limit": safe_limit},
    )
    items: list[dict[str, Any]] = []
    for row in res.mappings().all():
        msgs = _parse_messages_jsonb(row.get("messages"))
        preview = str(msgs[-1].get("content") or "").strip()[:120] if msgs else ""
        items.append(
            {
                "id": str(row["id"]),
                "title": str(row.get("title") or "Percakapan Baru"),
                "kanal": str(row.get("kanal") or "web"),
                "message_count": int(row.get("message_count") or len(msgs)),
                "is_pinned": bool(row.get("is_pinned", False)),
                "last_message_preview": preview,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    return items


async def get_session(
    db: AsyncSession,
    user_scope: UserScope,
    session_id: str,
) -> dict[str, Any] | None:
    """Fetch a single analytics chat session owned by the caller."""
    owner_key = resolve_owner_key(user_scope)
    res = await db.execute(
        text(
            """
            SELECT id, owner_key, user_id, user_email, kanal, title, messages,
                   message_count, is_pinned, created_at, updated_at
            FROM app.analytics_sessions
            WHERE id = :id AND owner_key = :owner_key
            """
        ),
        {"id": session_id.strip(), "owner_key": owner_key},
    )
    row = res.mappings().first()
    return _serialize_session_detail(dict(row)) if row else None


async def ensure_or_create_session(
    db: AsyncSession,
    user_scope: UserScope,
    session_id: str | None,
) -> dict[str, Any]:
    """Return an owned session by ID, or create a new one when session_id is 'new'/empty."""
    cleaned = (session_id or "").strip()
    if not cleaned or cleaned.lower() == "new":
        return await create_session(db, user_scope)

    existing = await get_session(db, user_scope, cleaned)
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesi percakapan tidak ditemukan.",
        )
    return existing


async def append_session_turn(
    db: AsyncSession,
    *,
    session_id: str,
    owner_key: str,
    mode: Literal["text", "voice"],
    user_content: str,
    assistant_content: str,
    status_text: str,
    periode: str | None = None,
    chart_url: str | None = None,
    query_dipakai: Any = None,
) -> dict[str, Any]:
    """Append a user+assistant exchange into app.analytics_sessions.messages JSONB."""
    res = await db.execute(
        text(
            """
            SELECT id, title, messages
            FROM app.analytics_sessions
            WHERE id = :id AND owner_key = :owner_key
            """
        ),
        {"id": session_id, "owner_key": owner_key},
    )
    row = res.mappings().first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesi percakapan tidak ditemukan.",
        )

    existing_title = str(row.get("title") or "Percakapan Baru")
    messages = _parse_messages_jsonb(row.get("messages"))
    now_iso = datetime.now(timezone.utc).isoformat()

    messages.append(
        {
            "id": f"msg-{uuid.uuid4().hex[:12]}",
            "role": "user",
            "mode": mode,
            "content": user_content,
            "created_at": now_iso,
        }
    )
    messages.append(
        {
            "id": f"msg-{uuid.uuid4().hex[:12]}",
            "role": "assistant",
            "mode": mode,
            "content": assistant_content,
            "status": status_text,
            "periode": periode,
            "chart_url": chart_url,
            "query_dipakai": query_dipakai,
            "created_at": now_iso,
        }
    )
    messages = messages[-MAX_STORED_SESSION_MESSAGES:]

    next_title = (
        _derive_session_title(user_content)
        if existing_title == "Percakapan Baru"
        else existing_title
    )

    updated_res = await db.execute(
        text(
            """
            UPDATE app.analytics_sessions
            SET title = :title,
                messages = CAST(:messages AS jsonb),
                message_count = :message_count,
                updated_at = now()
            WHERE id = :id AND owner_key = :owner_key
            RETURNING id, owner_key, user_id, user_email, kanal, title, messages,
                      message_count, is_pinned, created_at, updated_at
            """
        ),
        {
            "id": session_id,
            "owner_key": owner_key,
            "title": next_title,
            "messages": json.dumps(messages),
            "message_count": len(messages),
        },
    )
    updated = updated_res.mappings().one()
    await db.commit()
    return _serialize_session_detail(dict(updated))


async def set_session_pinned(
    db: AsyncSession,
    user_scope: UserScope,
    session_id: str,
    is_pinned: bool,
) -> dict[str, Any] | None:
    """Update pinned state on a user's analytics chat session."""
    owner_key = resolve_owner_key(user_scope)
    clean_id = session_id.strip()
    res = await db.execute(
        text(
            """
            UPDATE app.analytics_sessions
            SET is_pinned = :is_pinned
            WHERE id = :id AND owner_key = :owner_key
            RETURNING id, owner_key, user_id, user_email, kanal, title, messages,
                      message_count, is_pinned, created_at, updated_at
            """
        ),
        {"id": clean_id, "owner_key": owner_key, "is_pinned": bool(is_pinned)},
    )
    row = res.mappings().first()
    if not row:
        return None
    await db.commit()
    return _serialize_session_detail(dict(row))


async def delete_session(
    db: AsyncSession,
    user_scope: UserScope,
    session_id: str,
) -> bool:
    """Delete a user's session and purge its LangChain memory rows in chat_memory."""
    owner_key = resolve_owner_key(user_scope)
    clean_id = session_id.strip()
    res = await db.execute(
        text(
            """
            DELETE FROM app.analytics_sessions
            WHERE id = :id AND owner_key = :owner_key
            RETURNING id
            """
        ),
        {"id": clean_id, "owner_key": owner_key},
    )
    deleted = res.mappings().first()
    if not deleted:
        return False

    await db.execute(
        text("DELETE FROM chat_memory.n8n_chat_histories WHERE session_id = :id"),
        {"id": clean_id},
    )
    await db.commit()
    return True


async def _post_to_n8n(
    webhook_path: str,
    timeout_seconds: float,
    **request_kwargs: Any,
) -> dict[str, Any]:
    """Post a request to n8n injecting X-Webhook-Secret and mapping failures to HTTP 502."""
    base_url = settings.N8N_BASE_URL.strip().rstrip("/")
    if not base_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Konfigurasi layanan asisten analitik belum tersedia.",
        )

    url = f"{base_url}/{webhook_path.lstrip('/')}"
    headers = dict(request_kwargs.pop("headers", {}) or {})
    secret = settings.N8N_WEBHOOK_SECRET.strip()
    if secret:
        headers["X-Webhook-Secret"] = secret

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(url, headers=headers, **request_kwargs)
    except httpx.TimeoutException as exc:
        logger.warning("n8n webhook timeout calling %s: %s", url, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Asisten analitik tidak merespons dalam {int(timeout_seconds)} detik. Silakan coba lagi.",
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("n8n webhook unreachable at %s: %s", url, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Asisten analitik sedang tidak dapat dijangkau. Silakan coba beberapa saat lagi.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error calling n8n webhook %s", url)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Terjadi gangguan saat menghubungi asisten analitik. Silakan coba lagi.",
        ) from exc

    if not (200 <= resp.status_code < 300):
        detail = _extract_error_detail(resp)
        logger.warning("n8n webhook %s returned HTTP %s: %s", url, resp.status_code, detail)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Asisten analitik belum dapat memproses permintaan ({resp.status_code}): {detail}",
        )

    try:
        data = resp.json()
    except ValueError as exc:
        logger.warning("n8n webhook %s returned non-JSON payload", url)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Respons asisten analitik tidak dapat dibaca. Silakan coba lagi.",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Format respons asisten analitik tidak sesuai. Silakan coba lagi.",
        )
    return data


_RAG_ALLOWED_ROLES: frozenset[str] = frozenset(
    {"executive", "supervisor", "operator", "regional"}
)


def _normalize_rag_role(role: str | None) -> str:
    """Normalize role name fail-closed to 'umum_only' when missing or unrecognized."""
    cleaned = (role or "").strip().lower()
    return cleaned if cleaned in _RAG_ALLOWED_ROLES else "umum_only"


def _normalize_branch_id(branch_id: str | None) -> str:
    """Return concrete branch label or 'ALL' when unset."""
    return (branch_id or "").strip() or "ALL"


_SUPPORTED_AUDIO_EXT_MIME: dict[str, str] = {
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "mp4": "audio/mp4",
    "mpeg": "audio/mpeg",
    "mpga": "audio/mpeg",
    "webm": "audio/webm",
    "flac": "audio/flac",
}

_AUDIO_MIME_TO_EXT: dict[str, str] = {
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/webm": "webm",
    "audio/flac": "flac",
    "audio/x-flac": "flac",
}


def _normalize_audio_upload(filename: str, content_type: str) -> tuple[str, str]:
    """Strip codec params and normalize browser audio uploads for OpenAI STT."""
    raw_name = (filename or "voice.ogg").strip() or "voice.ogg"
    base_name = Path(raw_name).stem or "voice"
    raw_ext = Path(raw_name).suffix.lstrip(".").lower()
    base_mime = (content_type or "").split(";")[0].strip().lower()

    if raw_ext in {"oga", "ogg"} or base_mime in {"audio/oga", "audio/opus"}:
        return f"{base_name}.ogg", "audio/ogg"

    if raw_ext in _SUPPORTED_AUDIO_EXT_MIME:
        target_mime = (
            base_mime
            if base_mime in _AUDIO_MIME_TO_EXT
            else _SUPPORTED_AUDIO_EXT_MIME[raw_ext]
        )
        return f"{base_name}.{raw_ext}", target_mime

    if base_mime in _AUDIO_MIME_TO_EXT:
        target_ext = _AUDIO_MIME_TO_EXT[base_mime]
        return f"{base_name}.{target_ext}", _SUPPORTED_AUDIO_EXT_MIME[target_ext]

    return f"{base_name}.ogg", "audio/ogg"


async def transcribe_voice_audio(
    filename: str,
    content: bytes,
    content_type: str,
) -> str:
    """Transcribe a voice audio upload directly via OpenAI STT for immediate UI feedback."""
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File audio 'suara' tidak boleh kosong.",
        )

    api_key = settings.OPENAI_API_KEY.strip()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Layanan transkripsi suara langsung belum dikonfigurasi.",
        )

    safe_name, safe_mime = _normalize_audio_upload(filename, content_type)
    url = "https://api.openai.com/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                url,
                headers=headers,
                files={"file": (safe_name, content, safe_mime)},
                data={"model": "gpt-transcribe", "language": "id"},
            )
    except httpx.TimeoutException as exc:
        logger.warning("OpenAI STT timeout: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Layanan transkripsi suara tidak merespons tepat waktu. Silakan coba lagi.",
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("OpenAI STT unreachable: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Layanan transkripsi suara sedang tidak dapat dijangkau. Silakan coba lagi.",
        ) from exc
    except Exception as exc:
        logger.warning("Unexpected error calling OpenAI STT: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Terjadi gangguan saat mentranskripsi audio. Silakan coba lagi.",
        ) from exc

    if not (200 <= resp.status_code < 300):
        logger.warning("OpenAI STT returned HTTP %s", resp.status_code)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Gagal mentranskripsi audio (HTTP {resp.status_code}). Silakan coba rekam ulang.",
        )

    try:
        data = resp.json()
    except ValueError as exc:
        logger.warning("OpenAI STT returned non-JSON payload")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Hasil transkripsi suara tidak dapat dibaca. Silakan coba lagi.",
        ) from exc

    return str((data or {}).get("text") or "").strip() if isinstance(data, dict) else ""


async def synthesize_voice_reply(answer_text: str) -> tuple[str | None, str | None]:
    """Generate fail-soft Indonesian Opus TTS audio from an assistant reply."""
    cleaned = (answer_text or "").strip()[:700]
    api_key = settings.OPENAI_API_KEY.strip()
    if not cleaned or not api_key:
        return None, None

    url = "https://api.openai.com/v1/audio/speech"
    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "model": "gpt-4o-mini-tts",
        "voice": "alloy",
        "response_format": "opus",
        "instructions": "Bicara tenang dan jelas dalam bahasa Indonesia, seperti analis yang melaporkan angka.",
        "input": cleaned,
    }
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except Exception as exc:
        logger.warning("Fail-soft OpenAI TTS request error: %s", type(exc).__name__)
        return None, None

    if not (200 <= resp.status_code < 300) or not resp.content:
        logger.warning("Fail-soft OpenAI TTS returned HTTP %s", resp.status_code)
        return None, None

    return "audio/ogg", base64.b64encode(resp.content).decode("ascii")


async def proxy_tanya_data(
    question: str,
    session_id: str | None = None,
    *,
    kanal: str = "web",
    user_role: str | None = None,
    branch_id: str | None = None,
) -> dict[str, Any]:
    """Forward an analytical question to n8n /webhook/tanya-data with optional session_id."""
    cleaned = (question or "").strip()
    if len(cleaned) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pertanyaan minimal 2 karakter.",
        )

    resolved_kanal = "suara" if (kanal or "").strip().lower() == "suara" else "web"
    body: dict[str, Any] = {
        "pertanyaan": cleaned,
        "kanal": resolved_kanal,
        "user_role": _normalize_rag_role(user_role),
        "branch_id": _normalize_branch_id(branch_id),
    }
    clean_sid = (session_id or "").strip()
    if clean_sid:
        body["session_id"] = clean_sid

    data = await _post_to_n8n(
        webhook_path="webhook/tanya-data",
        timeout_seconds=120.0,
        json=body,
        headers={"Content-Type": "application/json"},
    )
    return {
        "status": str(data.get("status") or "dijawab"),
        "jawaban": str(data.get("jawaban") or data.get("message") or ""),
        "periode": data.get("periode"),
        "chart_url": data.get("chart_url"),
        "query_dipakai": data.get("query_dipakai"),
        "session_id": clean_sid or data.get("session_id"),
    }


async def proxy_tanya_suara(
    filename: str,
    content: bytes,
    content_type: str,
    session_id: str | None = None,
    *,
    user_role: str | None = None,
    branch_id: str | None = None,
) -> dict[str, Any]:
    """Forward an audio voice question multipart upload to n8n /webhook/tanya-suara."""
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File audio 'suara' tidak boleh kosong.",
        )

    safe_name = (filename or "voice.ogg").strip() or "voice.ogg"
    safe_mime = (content_type or "audio/ogg").strip() or "audio/ogg"
    clean_sid = (session_id or "").strip()

    form_data: dict[str, str] = {
        "user_role": _normalize_rag_role(user_role),
        "branch_id": _normalize_branch_id(branch_id),
    }
    if clean_sid:
        form_data["session_id"] = clean_sid

    post_kwargs: dict[str, Any] = {
        "files": {"suara": (safe_name, content, safe_mime)},
        "data": form_data,
    }

    data = await _post_to_n8n(
        webhook_path="webhook/tanya-suara",
        timeout_seconds=150.0,
        **post_kwargs,
    )
    return {
        "pertanyaan_terbaca": data.get("pertanyaan_terbaca"),
        "status": str(data.get("status") or "dijawab"),
        "jawaban": str(data.get("jawaban") or data.get("message") or ""),
        "periode": data.get("periode"),
        "chart_url": data.get("chart_url"),
        "query_dipakai": data.get("query_dipakai"),
        "audio_mime": data.get("audio_mime"),
        "audio_base64": data.get("audio_base64"),
        "session_id": clean_sid or data.get("session_id"),
    }


async def list_audit_queries(
    db: AsyncSession,
    user_scope: UserScope | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return latest AI analytics audit records scoped by RBAC role."""
    safe_limit = max(1, min(int(limit), 50))
    params: dict[str, Any] = {"limit": safe_limit}
    where_clause = ""
    if user_scope is None or not user_scope.is_executive:
        params["user_role"] = _normalize_rag_role(user_scope.scope if user_scope else None)
        where_clause = "WHERE (user_role = :user_role OR (user_role IS NULL AND used_rag = false))"

    res = await db.execute(
        text(
            f"""
            SELECT id, waktu, kanal, pertanyaan, status, jawaban, query_dipakai, chart_url, user_role, used_rag
            FROM app.audit_query
            {where_clause}
            ORDER BY waktu DESC, id DESC
            LIMIT :limit
            """
        ),
        params,
    )
    return [_serialize_row(dict(row)) for row in res.mappings().all()]
