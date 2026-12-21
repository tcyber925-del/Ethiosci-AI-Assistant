from typing import Optional
from uuid import UUID

from pydantic import Field

from src.schemas.base import SchemaModel
from src.schemas.common import LanguageEnum, SubjectEnum
from src.schemas.conversation import SOCRATIC_FIRST_DEFAULT


class TutorRequest(SchemaModel):
    user_id: Optional[UUID] = None
    question: str
    grade_level: Optional[int] = None
    subject: Optional[SubjectEnum] = None
    topic: Optional[str] = None
    language: LanguageEnum = LanguageEnum.EN
    use_rag: bool = True
    model: Optional[str] = None
    # None means "no preference" and resolves to Socratic-first tutoring; an
    # explicit False selects direct explanation.
    socratic_mode: Optional[bool] = None
    hint_level: int = 0
    reveal_answer: bool = False
    misconception_detected: bool = False
    misconception_correction: str = ""
    session_id: Optional[str] = None
    generate_diagram: bool = True
    stream: bool = False
    metadata: Optional[dict] = None


class TutorResponse(SchemaModel):
    answer: str
    language: str
    sources: list[str] = []
    model_used: str
    confidence: float
    status: str = "approved"
    requires_teacher_review: bool = False
    session_id: str = ""
    socratic_mode: bool = SOCRATIC_FIRST_DEFAULT
    socratic_stage: str = ""
    socratic_focus: str = ""
    socratic_understanding: str = ""
    socratic_next_question: str = ""
    hint_level: int = 0
    reveal_answer: bool = False
    misconception_detected: bool = False
    misconception_correction: str = ""
    xp_awarded: int = 0
    level_up: bool = False
    new_level: int = 0
    diagram_svg: str = ""
    diagram_labels: list[dict] = Field(default_factory=list)
    diagram_title: str = ""
    diagram_textbook_ref: str = ""
