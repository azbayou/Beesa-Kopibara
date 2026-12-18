"""Authenticated AI Analytics proxy & session memory router (/api/v1/analytics/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import UserScope, get_current_user_scope
from app.models.shop_schemas import (
    AnalyticsChatRequest,
    AnalyticsChatResponse,
    AnalyticsSessionCreateRequest,
    AnalyticsSessionDetail,
    AnalyticsSessionListResponse,
    AnalyticsSessionSummary,
    AnalyticsSessionUpdateRequest,
    AnalyticsVoiceResponse,
    AnalyticsVoiceTranscribeResponse,
    AuditQueryItem,
)
from app.services import analytics_service

router = APIRouter(prefix="/api/v1/analytics", tags=["AI Analytics"])

MAX_VOICE_UPLOAD_BYTES = 25 * 1024 * 1024


class AuditQueryListResponse(BaseModel):
    """Paginated-style list wrapper for app.audit_query records."""

    items: list[AuditQueryItem]
    total: int


@router.get("/sessions", response_model=AnalyticsSessionListResponse)
async def list_analytics_sessions(
    limit: int = Query(default=30, ge=1, le=100),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsSessionListResponse:
    """List the caller's analytics chat sessions ordered by most recent activity."""
    rows = await analytics_service.list_sessions(
        db=db,
        user_scope=user_scope,
        limit=limit,
    )
    items = [AnalyticsSessionSummary(**row) for row in rows]
    return AnalyticsSessionListResponse(items=items, total=len(items))


@router.post(
    "/sessions",
    response_model=AnalyticsSessionDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_analytics_session(
    payload: AnalyticsSessionCreateRequest | None = None,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsSessionDetail:
    """Create a new empty analytics chat session owned by the caller."""
    created = await analytics_service.create_session(
        db=db,
        user_scope=user_scope,
        title=payload.title if payload else None,
    )
    return AnalyticsSessionDetail(**created)


@router.get("/sessions/{session_id}", response_model=AnalyticsSessionDetail)
async def get_analytics_session(
    session_id: str,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsSessionDetail:
    """Return a single analytics chat session with its JSONB messages."""
    found = await analytics_service.get_session(
        db=db,
        user_scope=user_scope,
        session_id=session_id,
    )
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesi percakapan tidak ditemukan.",
        )
    return AnalyticsSessionDetail(**found)


@router.patch("/sessions/{session_id}", response_model=AnalyticsSessionDetail)
async def update_analytics_session(
    session_id: str,
    payload: AnalyticsSessionUpdateRequest,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsSessionDetail:
    """Pin or unpin a user's analytics chat session."""
    updated = await analytics_service.set_session_pinned(
        db=db,
        user_scope=user_scope,
        session_id=session_id,
        is_pinned=payload.is_pinned,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesi percakapan tidak ditemukan.",
        )
    return AnalyticsSessionDetail(**updated)


@router.delete("/sessions/{session_id}")
async def delete_analytics_session(
    session_id: str,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Delete a user's analytics chat session and its LangChain memory rows."""
    deleted = await analytics_service.delete_session(
        db=db,
        user_scope=user_scope,
        session_id=session_id,
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesi percakapan tidak ditemukan.",
        )
    return {"ok": True, "deleted_id": session_id.strip()}


@router.post("/chat", response_model=AnalyticsChatResponse)
async def analytics_chat(
    payload: AnalyticsChatRequest,
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsChatResponse:
    """Proxy business analytics question to n8n wf_tanya_data with optional session memory and TTS."""
    branch_id = user_scope.effective_branch or "ALL"
    resolved_kanal = "suara" if payload.mode == "voice" else "web"
    if not payload.session_id:
        result = await analytics_service.proxy_tanya_data(
            payload.pertanyaan,
            kanal=resolved_kanal,
            user_role=user_scope.scope,
            branch_id=branch_id,
        )
        audio_mime: str | None = None
        audio_base64: str | None = None
        if payload.include_audio and result.get("jawaban"):
            audio_mime, audio_base64 = await analytics_service.synthesize_voice_reply(
                result["jawaban"]
            )
        return AnalyticsChatResponse(
            **result,
            audio_mime=audio_mime,
            audio_base64=audio_base64,
        )

    session = await analytics_service.ensure_or_create_session(
        db=db,
        user_scope=user_scope,
        session_id=payload.session_id,
    )
    result = await analytics_service.proxy_tanya_data(
        payload.pertanyaan,
        session_id=session["id"],
        kanal=resolved_kanal,
        user_role=user_scope.scope,
        branch_id=branch_id,
    )
    updated_session = await analytics_service.append_session_turn(
        db=db,
        session_id=session["id"],
        owner_key=analytics_service.resolve_owner_key(user_scope),
        mode=payload.mode,
        user_content=payload.pertanyaan,
        assistant_content=result.get("jawaban") or "",
        status_text=result.get("status") or "dijawab",
        periode=result.get("periode"),
        chart_url=result.get("chart_url"),
        query_dipakai=result.get("query_dipakai"),
    )
    audio_mime = None
    audio_base64 = None
    if payload.include_audio and result.get("jawaban"):
        audio_mime, audio_base64 = await analytics_service.synthesize_voice_reply(
            result["jawaban"]
        )
    return AnalyticsChatResponse(
        **result,
        audio_mime=audio_mime,
        audio_base64=audio_base64,
        session_title=updated_session["title"],
    )


@router.post("/voice/transcribe", response_model=AnalyticsVoiceTranscribeResponse)
async def analytics_voice_transcribe(
    suara: UploadFile = File(...),
    user_scope: UserScope = Depends(get_current_user_scope),
) -> AnalyticsVoiceTranscribeResponse:
    """Transcribe uploaded voice audio directly via OpenAI STT so UI can show text right away."""
    _ = user_scope
    content = await suara.read(MAX_VOICE_UPLOAD_BYTES + 1)
    if len(content) > MAX_VOICE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
            detail="Ukuran file audio melebihi batas maksimal 25 MB.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File audio 'suara' kosong.",
        )

    transcript = await analytics_service.transcribe_voice_audio(
        filename=suara.filename or "voice.ogg",
        content=content,
        content_type=suara.content_type or "audio/ogg",
    )
    return AnalyticsVoiceTranscribeResponse(text=transcript)


@router.post("/voice", response_model=AnalyticsVoiceResponse)
async def analytics_voice(
    suara: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsVoiceResponse:
    """Proxy voice note multipart upload to n8n wf_tanya_suara with optional session memory."""
    content = await suara.read(MAX_VOICE_UPLOAD_BYTES + 1)
    if len(content) > MAX_VOICE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
            detail="Ukuran file audio melebihi batas maksimal 25 MB.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File audio 'suara' kosong.",
        )

    clean_sid = (session_id or "").strip()
    branch_id = user_scope.effective_branch or "ALL"
    if not clean_sid:
        result = await analytics_service.proxy_tanya_suara(
            filename=suara.filename or "voice.ogg",
            content=content,
            content_type=suara.content_type or "audio/ogg",
            user_role=user_scope.scope,
            branch_id=branch_id,
        )
        return AnalyticsVoiceResponse(**result)

    session = await analytics_service.ensure_or_create_session(
        db=db,
        user_scope=user_scope,
        session_id=clean_sid,
    )
    result = await analytics_service.proxy_tanya_suara(
        filename=suara.filename or "voice.ogg",
        content=content,
        content_type=suara.content_type or "audio/ogg",
        session_id=session["id"],
        user_role=user_scope.scope,
        branch_id=branch_id,
    )
    user_transcript = str(result.get("pertanyaan_terbaca") or "").strip() or "Pertanyaan Suara"
    updated_session = await analytics_service.append_session_turn(
        db=db,
        session_id=session["id"],
        owner_key=analytics_service.resolve_owner_key(user_scope),
        mode="voice",
        user_content=user_transcript,
        assistant_content=result.get("jawaban") or "",
        status_text=result.get("status") or "dijawab",
        periode=result.get("periode"),
        chart_url=result.get("chart_url"),
        query_dipakai=result.get("query_dipakai"),
    )
    return AnalyticsVoiceResponse(
        **result,
        session_title=updated_session["title"],
    )


@router.get("/audit", response_model=AuditQueryListResponse)
async def analytics_audit(
    limit: int = Query(default=20, ge=1, le=50),
    user_scope: UserScope = Depends(get_current_user_scope),
    db: AsyncSession = Depends(get_db),
) -> AuditQueryListResponse:
    """List latest AI Tanya Data / Suara query history from app.audit_query scoped by RBAC role."""
    rows = await analytics_service.list_audit_queries(
        db=db,
        user_scope=user_scope,
        limit=limit,
    )
    items = [AuditQueryItem(**row) for row in rows]
    return AuditQueryListResponse(items=items, total=len(items))
