import re
from typing import Any, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from src.api.auth import get_optional_current_user
from src.database.models import LessonPlan, Question, Quiz, User
from src.database.session import get_session
from src.export.docx_exporter import export_lesson_plan_to_docx, export_quiz_to_docx
from src.export.pdf_exporter import export_lesson_plan_to_pdf, export_quiz_to_pdf
from src.voice.providers import speech_registry as _speech_registry
from src.voice.validation import validate_language_and_voice, validate_tts_text

logger = structlog.get_logger()
router = APIRouter(prefix="/export", tags=["Export"])

_AUDIO_MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "pcm": "audio/pcm",
}


def _quiz_audio_text(quiz_data: dict[str, Any], questions_data: list[dict[str, Any]]) -> str:
    lines = [
        str(quiz_data.get("title") or "Quiz"),
        f"Grade {quiz_data.get('grade_level')}" if quiz_data.get("grade_level") else "",
        str(quiz_data.get("topic") or ""),
    ]
    for idx, q in enumerate(questions_data, start=1):
        lines.append(f"{idx}. {q.get('question_text') or ''}")
        options = q.get("options") or []
        if isinstance(options, str):
            options = [options]
        for letter, option in zip("ABCDEF", options, strict=False):
            option_text = str(option).strip()
            if re.match(r"^[A-Fa-f]\s*[).:]\s*", option_text):
                lines.append(option_text)
            else:
                lines.append(f"{letter}) {option_text}")
        if q.get("correct_answer"):
            lines.append(f"Answer: {q['correct_answer']}")
        if q.get("explanation"):
            lines.append(f"Explanation: {q['explanation']}")
    return "\n".join(line for line in lines if line and str(line).strip())


def _lesson_plan_audio_text(lesson_data: dict[str, Any]) -> str:
    lines = [
        f"Lesson Plan: {lesson_data.get('topic') or ''}",
        f"Grade {lesson_data.get('grade_level')}" if lesson_data.get("grade_level") else "",
        f"Objective: {lesson_data.get('objective') or ''}",
        f"Prior Knowledge: {lesson_data.get('prior_knowledge') or ''}",
        f"Explanation: {lesson_data.get('explanation') or ''}",
    ]
    activities = lesson_data.get("activities") or []
    if activities:
        lines.append("Activities:")
        for activity in activities:
            if isinstance(activity, dict):
                title = activity.get("title") or activity.get("name") or str(activity)
                duration = activity.get("duration")
                lines.append(f"- {title}" + (f" ({duration})" if duration else ""))
            else:
                lines.append(f"- {activity}")
    lines.extend(
        [
            f"Assessment: {lesson_data.get('assessment') or ''}",
            f"Homework: {lesson_data.get('homework') or ''}",
            f"Teacher Notes: {lesson_data.get('teacher_notes') or ''}",
        ]
    )
    return "\n".join(line for line in lines if line and str(line).strip())


async def _audio_export_response(
    text: str,
    language: Optional[str],
    voice: Optional[str],
    filename_stem: str,
) -> Response:
    language, voice = validate_language_and_voice(language, voice)
    text = validate_tts_text(text)
    result = await _speech_registry.synthesize(text, language=language, voice=voice)
    fmt = (result.format or "mp3").lower()
    media_type = _AUDIO_MEDIA_TYPES.get(fmt, f"audio/{fmt}")
    filename = f"{filename_stem}.{fmt}"
    return Response(
        content=result.audio_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/quiz/{quiz_id}")
async def export_quiz(
    quiz_id: str,
    format: str = Query("docx", pattern="^(docx|pdf|audio)$"),
    language: Optional[str] = Query(None),
    voice: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    from uuid import UUID

    if format == "audio":
        if current_user is None:
            raise HTTPException(status_code=401, detail="Authentication required for audio export")
        try:
            validate_language_and_voice(language, voice)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        item_uuid = UUID(quiz_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid quiz ID")

    try:
        quiz = await session.get(Quiz, item_uuid)
        if not quiz:
            raise HTTPException(status_code=404, detail="Quiz not found")

        questions_result = await session.execute(
            select(Question).where(Question.quiz_id == item_uuid).order_by(Question.created_at)
        )
        questions = questions_result.scalars().all()

        quiz_data = {
            "title": quiz.title,
            "grade_level": quiz.grade_level,
            "topic": quiz.topic,
        }
        questions_data: list[dict[str, Any]] = [
            {
                "question_type": q.question_type,
                "question_text": q.question_text,
                "options": q.options if isinstance(q.options, list) else (q.options or []),
                "correct_answer": q.correct_answer,
                "explanation": q.explanation,
            }
            for q in questions
        ]

        if format == "audio":
            return await _audio_export_response(
                _quiz_audio_text(quiz_data, questions_data),
                language,
                voice,
                f"quiz_{quiz_id}",
            )

        if format == "docx":
            content = export_quiz_to_docx(quiz_data, questions_data)
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            filename = f"quiz_{quiz_id}.docx"
        else:
            content = export_quiz_to_pdf(quiz_data, questions_data)
            media_type = "application/pdf"
            filename = f"quiz_{quiz_id}.pdf"

        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=422, detail="Unsupported export language") from exc
    except Exception as e:
        logger.error("quiz_export_error", error_type=type(e).__name__)
        raise HTTPException(status_code=500, detail="Export failed") from e


@router.get("/lesson-plan/{lesson_id}")
async def export_lesson_plan(
    lesson_id: str,
    format: str = Query("docx", pattern="^(docx|pdf|audio)$"),
    language: Optional[str] = Query(None),
    voice: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    from uuid import UUID

    if format == "audio":
        if current_user is None:
            raise HTTPException(status_code=401, detail="Authentication required for audio export")
        try:
            validate_language_and_voice(language, voice)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        item_uuid = UUID(lesson_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid lesson plan ID")

    try:
        lesson = await session.get(LessonPlan, item_uuid)
        if not lesson:
            raise HTTPException(status_code=404, detail="Lesson plan not found")

        lesson_data = {
            "grade_level": lesson.grade_level,
            "topic": lesson.topic,
            "objective": lesson.objective,
            "prior_knowledge": lesson.prior_knowledge,
            "explanation": lesson.explanation,
            "activities": lesson.activities
            if isinstance(lesson.activities, list)
            else (lesson.activities or []),
            "assessment": lesson.assessment,
            "homework": lesson.homework,
            "teacher_notes": lesson.teacher_notes,
        }

        if format == "audio":
            return await _audio_export_response(
                _lesson_plan_audio_text(lesson_data),
                language,
                voice,
                f"lesson_plan_{lesson_id}",
            )

        if format == "docx":
            content = export_lesson_plan_to_docx(lesson_data)
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            filename = f"lesson_plan_{lesson_id}.docx"
        else:
            content = export_lesson_plan_to_pdf(lesson_data)
            media_type = "application/pdf"
            filename = f"lesson_plan_{lesson_id}.pdf"

        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=422, detail="Unsupported export language") from exc
    except Exception as e:
        logger.error("lesson_plan_export_error", error_type=type(e).__name__)
        raise HTTPException(status_code=500, detail="Export failed") from e
