from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.students import Student, StudentSubject
from app.models.subjects import ClassSubject, Subject
from app.schemas.scores import scoreSchema, enrollmentSchema
from app.security import get_current_user
from app.services.scores import score_service

scoresrouter = APIRouter(prefix="/scores", tags=["Scores"])


@scoresrouter.post("/")
def add_or_update_score(
    schema: scoreSchema,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    score = score_service.add_update_score(db=db, schema=schema, current_user=current_user)
    return score


@scoresrouter.get("/entry/{class_id}")
def get_score_entry(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = score_service.get_score_entry(db=db, class_id=class_id, current_user=current_user)
    return result


@scoresrouter.get("/class-results/{class_id}")
def get_class_results(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = score_service.get_class_results(db=db, class_id=class_id, current_user=current_user)
    return result


@scoresrouter.get("/student-result/{student_id}")
def get_student_result(
    student_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = score_service.get_student_score(db=db, student_id=student_id, current_user=current_user)
    return result


@scoresrouter.get("/{student_id}")
def get_student_result_legacy(
    student_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = score_service.get_student_score(db=db, student_id=student_id, current_user=current_user)
    return result


@scoresrouter.get("/term-sheet/{class_id}")
def get_term_sheet(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = score_service.get_class_results(db=db, class_id=class_id, current_user=current_user)
    return result


@scoresrouter.get("/enrollment/{class_id}")
def get_student_enrollment(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    students = (
        db.query(Student)
        .filter(Student.class_id == class_id)
        .order_by(Student.class_number.asc(), Student.name.asc())
        .all()
    )
    subject_links = (
        db.query(ClassSubject)
        .join(Subject, Subject.id == ClassSubject.subject_id)
        .filter(ClassSubject.class_id == class_id, Subject.subject_type == "elective")
        .order_by(Subject.name.asc())
        .all()
    )
    student_ids = [student.id for student in students]
    enrollments = (
        db.query(StudentSubject)
        .filter(StudentSubject.student_id.in_(student_ids))
        .all()
    ) if student_ids else []
    enrolled_pairs = {(e.student_id, e.subject_id) for e in enrollments}

    return {
        "students": [
            {"id": student.id, "name": student.name, "class_number": student.class_number}
            for student in students
        ],
        "subjects": [
            {"id": link.subject_id, "name": link.subject.name}
            for link in subject_links
        ],
        "enrolled": [
            [student_id, subject_id]
            for student_id, subject_id in enrolled_pairs
        ],
    }


@scoresrouter.post("/enrollment/{student_id}")
def set_student_enrollment(
    student_id: int,
    schema: enrollmentSchema,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    student = db.query(Student).filter(Student.id == student_id).first()
    if not student:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

    valid_subject_ids = {
        link.subject_id
        for link in db.query(ClassSubject).filter(ClassSubject.class_id == student.class_id).all()
    }
    for subject_id in schema.subject_ids:
        if subject_id not in valid_subject_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Subject {subject_id} is not assigned to this student's class",
            )

    db.query(StudentSubject).filter(StudentSubject.student_id == student_id).delete()
    for subject_id in schema.subject_ids:
        db.add(StudentSubject(student_id=student_id, subject_id=subject_id))
    db.commit()
    return {"student_id": student_id, "subject_ids": schema.subject_ids}


@scoresrouter.delete("/enrollment/{student_id}/{subject_id}")
def remove_student_enrollment(
    student_id: int,
    subject_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    link = (
        db.query(StudentSubject)
        .filter_by(student_id=student_id, subject_id=subject_id)
        .first()
    )
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Enrollment not found")
    db.delete(link)
    db.commit()
    return {"student_id": student_id, "subject_id": subject_id, "removed": True}
