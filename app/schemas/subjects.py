from typing import Optional, List

from pydantic import BaseModel, Field


class addSubjectSchema(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    subject_type: Optional[str] = Field(default="core")


class subjectClassSchema(BaseModel):
    class_id: int
    subject_id: int
    teacher_id: Optional[int] = None


class bulkAssignSchema(BaseModel):
    class_id: int
    subject_ids: List[int]
    teacher_id: Optional[int] = None
