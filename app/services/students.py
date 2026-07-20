from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.students import Student
from app.schemas.students import StudentCreateSchema
from app.services.classes import class_service


class StudentService:
    def _next_adm_base(self, db: Session) -> int:
        rows = db.query(Student.admission_number).filter(Student.admission_number.like("ADM-%")).all()
        max_num = 0
        for (adm,) in rows:
            try:
                num = int(adm.split("-")[1])
                if num > max_num:
                    max_num = num
            except (IndexError, ValueError):
                pass
        return max_num + 1

    def get_by_id(self, db: Session, student_id: int) -> Student:
        student = db.query(Student).filter(Student.id == student_id).first()
        if not student:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
        return student

    def delete(self, db: Session, student_id: int):
        student = self.get_by_id(db, student_id)
        db.delete(student)
        db.commit()

    def bulk_upload(self, db: Session, class_id: int, names: list, genders: list):
        class_service.get_by_id(db, class_id)
        max_roll = db.query(func.max(Student.class_number)).filter(Student.class_id == class_id).scalar() or 0
        adm_base = self._next_adm_base(db)

        created = []
        skipped = []

        for i, name in enumerate(names):
            name = name.strip() if name else ""
            if len(name) < 2:
                skipped.append({"row": i + 2, "reason": "Name too short or empty"})
                continue

            max_roll += 1
            adm_number = f"ADM-{adm_base:04d}"
            adm_base += 1
            gender = genders[i] if i < len(genders) else None
            gender = gender.strip() if gender else None

            student = Student(
                name=name,
                class_id=class_id,
                class_number=max_roll,
                admission_number=adm_number,
                gender=gender or None,
            )
            db.add(student)
            db.flush()
            created.append({"name": name, "class_number": max_roll, "admission_number": adm_number})

        db.commit()
        return {"created": created, "skipped": skipped, "total_created": len(created), "total_skipped": len(skipped)}

    def create(self, db: Session, schema: StudentCreateSchema):
        class_obj = class_service.get_by_id(db, schema.class_id)
        duplicate_roll = (
            db.query(Student)
            .filter(Student.class_id == schema.class_id, Student.class_number == schema.class_number)
            .first()
        )
        if duplicate_roll:
            raise HTTPException(status_code=409, detail="A student already uses this class number")

        create_student = Student(
            name=schema.name.strip(),
            class_id=class_obj.id,
            class_number=schema.class_number,
            admission_number=schema.admission_number.strip() if schema.admission_number else None,
            gender=schema.gender.strip() if schema.gender else None,
        )
        db.add(create_student)
        db.commit()
        db.refresh(create_student)
        return create_student

    def fetch_by_class_id(self, db: Session, class_id: int):
        students = (
            db.query(Student)
            .filter(Student.class_id == class_id)
            .order_by(Student.class_number.asc(), Student.name.asc())
            .all()
        )
        return students

student_service = StudentService()
