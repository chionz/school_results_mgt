from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.classes import Class
from app.models.scores import Score
from app.models.students import Student, StudentSubject
from app.models.subjects import ClassSubject, Subject
from app.models.users import User
from app.schemas.scores import scoreSchema
from app.services.classes import class_service


class ScoreService:
    @staticmethod
    def grade_from_score(score: float) -> str:
        if score >= 70:
            return "A"
        if score >= 60:
            return "B"
        if score >= 50:
            return "C"
        if score >= 40:
            return "D"
        return "F"

    @staticmethod
    def remark_from_score(score: float) -> str:
        if score >= 70:
            return "Excellent"
        if score >= 60:
            return "Very Good"
        if score >= 50:
            return "Good"
        if score >= 40:
            return "Pass"
        return "Failed"

    def _get_class_subjects(self, db: Session, class_id: int):
        return (
            db.query(ClassSubject)
            .join(Subject, Subject.id == ClassSubject.subject_id)
            .filter(ClassSubject.class_id == class_id)
            .order_by(Subject.name.asc())
            .all()
        )

    def _get_students(self, db: Session, class_id: int):
        return (
            db.query(Student)
            .filter(Student.class_id == class_id)
            .order_by(Student.class_number.asc(), Student.name.asc())
            .all()
        )

    def _get_student_enrollments(self, db: Session, student_ids: list[int]):
        if not student_ids:
            return {}
        enrollments = (
            db.query(StudentSubject)
            .filter(StudentSubject.student_id.in_(student_ids))
            .all()
        )
        enrolled: dict[int, set[int]] = {}
        for link in enrollments:
            enrolled.setdefault(link.student_id, set()).add(link.subject_id)
        return enrolled

    def _score_map(self, db: Session, student_ids: list[int], subject_ids: list[int]):
        if not student_ids or not subject_ids:
            return {}
        scores = (
            db.query(Score)
            .filter(Score.student_id.in_(student_ids), Score.subject_id.in_(subject_ids))
            .all()
        )
        return {(score.student_id, score.subject_id): score for score in scores}

    def add_update_score(self, db: Session, schema: scoreSchema, current_user: User):
        student = db.query(Student).filter(Student.id == schema.student_id).first()
        if not student:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

        assignment = (
            db.query(ClassSubject)
            .filter(
                ClassSubject.class_id == student.class_id,
                ClassSubject.subject_id == schema.subject_id,
            )
            .first()
        )
        if not assignment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Subject is not assigned to this student's class",
            )

        if not class_service.can_edit_subject_scores(
            current_user=current_user,
            class_id=student.class_id,
            subject_id=schema.subject_id,
            db=db,
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to edit this subject",
            )

        subject = (
            db.query(Subject)
            .filter(Subject.id == schema.subject_id)
            .first()
        )
        is_elective = bool(subject) and (subject.subject_type or "core") == "elective"

        if is_elective:
            enrolled = (
                db.query(StudentSubject)
                .filter_by(student_id=schema.student_id, subject_id=schema.subject_id)
                .first()
            )
            if not enrolled:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Student is not enrolled in this subject",
                )

        score = db.query(Score).filter_by(student_id=schema.student_id, subject_id=schema.subject_id).first()
        provided_fields = schema.model_fields_set
        if score:
            for field_name in ("test1", "test2", "test3", "exam"):
                if field_name in provided_fields:
                    value = getattr(schema, field_name)
                    setattr(score, field_name, value if value is not None else 0)
        else:
            score = Score(
                student_id=schema.student_id,
                subject_id=schema.subject_id,
                test1=schema.test1 or 0,
                test2=schema.test2 or 0,
                test3=schema.test3 or 0,
                exam=schema.exam or 0,
            )
            db.add(score)
        db.commit()
        db.refresh(score)
        return {
            "student_id": score.student_id,
            "subject_id": score.subject_id,
            "test1": score.test1,
            "test2": score.test2,
            "test3": score.test3,
            "exam": score.exam,
            "total": score.test1 + score.test2 + score.test3 + score.exam,
        }

    def build_class_dataset(self, db: Session, class_id: int):
        class_obj = db.query(Class).filter(Class.id == class_id).first()
        if not class_obj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")

        subject_links = self._get_class_subjects(db, class_id)
        students = self._get_students(db, class_id)
        subject_ids = [link.subject_id for link in subject_links]
        student_ids = [student.id for student in students]
        score_map = self._score_map(db, student_ids, subject_ids)
        enrolled_by_student = self._get_student_enrollments(db, student_ids)

        core_subject_ids = {
            link.subject_id
            for link in subject_links
            if (link.subject.subject_type or "core") == "core"
        }

        students_data = []
        totals = []

        subject_positions = {}

        for link in subject_links:
            subject_scores = []

            for student in students:
                is_core = link.subject_id in core_subject_ids
                offered = is_core or link.subject_id in enrolled_by_student.get(student.id, set())
                if not offered:
                    continue

                score = score_map.get((student.id, link.subject_id))

                total = (
                    (score.test1 if score else 0.0)
                    + (score.test2 if score else 0.0)
                    + (score.test3 if score else 0.0)
                    + (score.exam if score else 0.0)
                )

                subject_scores.append({
                    "student_id": student.id,
                    "total": total
                })

            # Sort descending
            subject_scores.sort(key=lambda x: x["total"], reverse=True)

            positions = {}
            current_position = 0
            last_total = None

            for idx, item in enumerate(subject_scores, start=1):
                if item["total"] != last_total:
                    current_position = idx

                positions[item["student_id"]] = current_position
                last_total = item["total"]

            subject_positions[link.subject_id] = positions

        for student in students:
            enrolled_subjects = enrolled_by_student.get(student.id, set())
            subject_rows = []
            student_total = 0.0
            offered_count = 0

            for link in subject_links:
                is_core = link.subject_id in core_subject_ids
                offered = is_core or link.subject_id in enrolled_subjects

                score = score_map.get((student.id, link.subject_id))
                test1 = score.test1 if score else 0.0
                test2 = score.test2 if score else 0.0
                test3 = score.test3 if score else 0.0
                exam = score.exam if score else 0.0
                total = test1 + test2 + test3 + exam

                if offered:
                    student_total += total
                    offered_count += 1

                subject_rows.append(
                    {
                        "subject_id": link.subject_id,
                        "subject_name": link.subject.name,
                        "subject_type": link.subject.subject_type or "core",
                        "teacher_id": link.teacher_id,
                        "teacher_name": link.teacher.full_name if link.teacher else None,
                        "test1": test1,
                        "test2": test2,
                        "test3": test3,
                        "exam": exam,
                        "total": total if offered else 0.0,
                        "average": round(total / 4, 2) if offered else 0.0,
                        "grade": self.grade_from_score(total) if offered else "–",
                        "remark": self.remark_from_score(total) if offered else "–",
                        "offered": offered,
                        "position": subject_positions[link.subject_id].get(student.id) if offered else None,
                        "positions": subject_positions.get(
                            link.subject_id, {}
                        ).get(student.id) if offered else None,
                    }
                )

            totals.append({"student_id": student.id, "total": student_total})
            students_data.append(
                {
                    "id": student.id,
                    "name": student.name,
                    "class_number": student.class_number,
                    "admission_number": student.admission_number,
                    "gender": student.gender,
                    "subjects": subject_rows,
                    "total": round(student_total, 2),
                    "average": round(student_total / offered_count, 2) if offered_count else 0,
                    "number_of_subjects": offered_count,
                    "max_total": offered_count * 100,
                }
            )

        sorted_totals = sorted(totals, key=lambda item: item["total"], reverse=True)
        position_map = {}
        current_position = 0
        last_total = None
        for index, item in enumerate(sorted_totals, start=1):
            if last_total != item["total"]:
                current_position = index
            position_map[item["student_id"]] = current_position
            last_total = item["total"]

        for student in students_data:
            student["position"] = position_map.get(student["id"])

        students_data.sort(key=lambda item: item["position"] or 0)

        return {
            "class_id": class_obj.id,
            "class_name": class_obj.name,
            "form_teacher_id": class_obj.form_teacher_id,
            "form_teacher_name": class_obj.form_teacher.full_name if class_obj.form_teacher else None,
            "subjects": [
                {
                    "id": link.subject_id,
                    "name": link.subject.name,
                    "subject_type": link.subject.subject_type or "core",
                    "teacher_id": link.teacher_id,
                    "teacher_name": link.teacher.full_name if link.teacher else None,
                }
                for link in subject_links
            ],
            "students": students_data,
            "student_count": len(students_data),
        }

    def build_class_dataset_for_entry(self, db: Session, class_id: int):
        class_obj = db.query(Class).filter(Class.id == class_id).first()
        if not class_obj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")

        subject_links = self._get_class_subjects(db, class_id)
        students = self._get_students(db, class_id)
        subject_ids = [link.subject_id for link in subject_links]
        student_ids = [student.id for student in students]
        score_map = self._score_map(db, student_ids, subject_ids)
        enrolled_by_student = self._get_student_enrollments(db, student_ids)

        core_subject_ids = {
            link.subject_id
            for link in subject_links
            if (link.subject.subject_type or "core") == "core"
        }

        students_data = []
        totals = []

        subject_positions = {}

        for link in subject_links:
            subject_scores = []

            for student in students:
                is_core = link.subject_id in core_subject_ids
                offered = is_core or link.subject_id in enrolled_by_student.get(student.id, set())
                if not offered:
                    continue

                score = score_map.get((student.id, link.subject_id))

                total = (
                    (score.test1 if score else 0.0)
                    + (score.test2 if score else 0.0)
                    + (score.test3 if score else 0.0)
                    + (score.exam if score else 0.0)
                )

                subject_scores.append({
                    "student_id": student.id,
                    "total": total
                })

            subject_scores.sort(key=lambda x: x["total"], reverse=True)

            positions = {}
            current_position = 0
            last_total = None

            for idx, item in enumerate(subject_scores, start=1):
                if item["total"] != last_total:
                    current_position = idx

                positions[item["student_id"]] = current_position
                last_total = item["total"]

            subject_positions[link.subject_id] = positions

        for student in students:
            enrolled_subjects = enrolled_by_student.get(student.id, set())
            subject_rows = []
            student_total = 0.0
            offered_count = 0

            for link in subject_links:
                is_core = link.subject_id in core_subject_ids
                offered = is_core or link.subject_id in enrolled_subjects

                score = score_map.get((student.id, link.subject_id))
                test1 = score.test1 if score else 0.0
                test2 = score.test2 if score else 0.0
                test3 = score.test3 if score else 0.0
                exam = score.exam if score else 0.0
                total = test1 + test2 + test3 + exam

                if offered:
                    student_total += total
                    offered_count += 1

                subject_rows.append(
                    {
                        "subject_id": link.subject_id,
                        "subject_name": link.subject.name,
                        "subject_type": link.subject.subject_type or "core",
                        "teacher_id": link.teacher_id,
                        "teacher_name": link.teacher.full_name if link.teacher else None,
                        "test1": test1,
                        "test2": test2,
                        "test3": test3,
                        "exam": exam,
                        "total": total if offered else 0.0,
                        "average": round(total / 4, 2) if offered else 0.0,
                        "grade": self.grade_from_score(total) if offered else "–",
                        "remark": self.remark_from_score(total) if offered else "–",
                        "offered": offered,
                        "position": subject_positions[link.subject_id].get(student.id) if offered else None,
                        "positions": subject_positions.get(
                            link.subject_id, {}
                        ).get(student.id) if offered else None,
                    }
                )

            totals.append({"student_id": student.id, "total": student_total})
            students_data.append(
                {
                    "id": student.id,
                    "name": student.name,
                    "class_number": student.class_number,
                    "admission_number": student.admission_number,
                    "gender": student.gender,
                    "subjects": subject_rows,
                    "total": round(student_total, 2),
                    "average": round(student_total / offered_count, 2) if offered_count else 0,
                    "number_of_subjects": offered_count,
                    "max_total": offered_count * 100,
                }
            )

        students_data.sort(key=lambda item: (item["class_number"] or 0, item["name"]))

        return {
            "class_id": class_obj.id,
            "class_name": class_obj.name,
            "form_teacher_id": class_obj.form_teacher_id,
            "form_teacher_name": class_obj.form_teacher.full_name if class_obj.form_teacher else None,
            "subjects": [
                {
                    "id": link.subject_id,
                    "name": link.subject.name,
                    "subject_type": link.subject.subject_type or "core",
                    "teacher_id": link.teacher_id,
                    "teacher_name": link.teacher.full_name if link.teacher else None,
                }
                for link in subject_links
            ],
            "students": students_data,
            "student_count": len(students_data),
        }

    def get_score_entry(self, db: Session, class_id: int, current_user: User):
        class_service.get_by_id(db, class_id)
        data = self.build_class_dataset_for_entry(db, class_id)

        if current_user.is_admin:
            allowed_subject_ids = {subject["id"] for subject in data["subjects"]}
        else:
            allowed_subject_ids = {
                subject["id"]
                for subject in data["subjects"]
                if subject["teacher_id"] == current_user.id
            }

        if not allowed_subject_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not assigned to edit any subject in this class",
            )

        data["subjects"] = [subject for subject in data["subjects"] if subject["id"] in allowed_subject_ids]
        for student in data["students"]:
            student["subjects"] = [
                subject for subject in student["subjects"] if subject["subject_id"] in allowed_subject_ids
            ]
        return data

    def get_class_results(self, db: Session, class_id: int, current_user: User):
        class_obj = class_service.get_by_id(db, class_id)
        if not class_service.can_view_class_results(current_user, class_obj):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the assigned form teacher or an administrator can view class results",
            )
        return self.build_class_dataset(db, class_id)

    def get_student_score(self, db: Session, student_id: int, current_user: User):
        student = db.query(Student).filter(Student.id == student_id).first()
        if not student:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

        class_obj = class_service.get_by_id(db, student.class_id)
        if not class_service.can_view_class_results(current_user, class_obj):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the assigned form teacher or an administrator can view result sheets",
            )

        class_data = self.build_class_dataset(db, student.class_id)
        student_result = next((item for item in class_data["students"] if item["id"] == student_id), None)
        #print(student_result)
        if not student_result:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student result not found")

        return {
            "student_info": {
                "id": student_result["id"],
                "name": student_result["name"],
                "class_id": student.class_id,
                "class_name": class_data["class_name"],
                "class_number": student_result["class_number"],
                "admission_number": student_result["admission_number"],
                "gender": student_result["gender"],
            },
            "subjects": [s for s in student_result["subjects"] if s.get("offered", True)],
            "number_of_subjects": student_result["number_of_subjects"],
            "overall_total": student_result["total"],
            "overall_average": student_result["average"],
            "max_total": student_result["max_total"],
            "position": student_result["position"],
            "form_teacher_name": class_data["form_teacher_name"],
            "student_count": class_data["student_count"]+5,
        }

score_service = ScoreService()
