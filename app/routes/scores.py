from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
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


def _build_term_sheet_workbook(data) -> bytes:
    subjects = data.get("subjects", [])
    students = data.get("students", [])

    wb = Workbook()
    ws = wb.active
    ws.title = "Term Score Sheet"

    n_subject_cols = len(subjects) * 6
    total_cols = 2 + n_subject_cols + 3
    last_col_letter = get_column_letter(total_cols)

    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="173047")
    header_font = Font(bold=True, color="FFFFFF", size=13)
    sub_header_fill = PatternFill("solid", fgColor="D9E2EC")
    sub_header_font = Font(bold=True, size=11)
    data_font = Font(size=13)
    data_font_bold = Font(bold=True, size=13)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    center_nowrap = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center")

    # Title rows
    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = "GOD KEEPS SECONDARY SCHOOL"
    ws["A1"].font = Font(bold=True, size=32)
    ws["A1"].alignment = center

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = (
        f"Termly Score Sheet  |  Class: {data.get('class_name', '')}  |  "
        f"Session: 2026/2027  |  Term: 1st  |  Students: {data.get('student_count', len(students))}"
    )
    ws["A2"].font = Font(bold=True, size=20)
    ws["A2"].alignment = center
    ws.row_dimensions[1].height = 67.5
    ws.row_dimensions[2].height = 45

    # Group header row (row 3)
    group_row = 3
    sub_row = 4
    ws.merge_cells(start_row=group_row, start_column=1, end_row=sub_row, end_column=1)
    ws.merge_cells(start_row=group_row, start_column=2, end_row=sub_row, end_column=2)
    for col, label in ((1, "Class no."), (2, "Student")):
        cell = ws.cell(row=group_row, column=col, value=label)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border

    sub_labels = ["T", "Exam", "Total", "Grade", "Avg", "Pos"]
    col = 3
    for subject in subjects:
        ws.merge_cells(start_row=group_row, start_column=col, end_row=group_row, end_column=col + 5)
        cell = ws.cell(row=group_row, column=col, value=subject.get("name", ""))
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border
        for offset, label in enumerate(sub_labels):
            sub_cell = ws.cell(row=sub_row, column=col + offset, value=label)
            sub_cell.font = sub_header_font
            sub_cell.fill = sub_header_fill
            sub_cell.alignment = center
            sub_cell.border = border
        col += 6

    for label in ("Grand Total", "Overall Avg", "Overall Pos"):
        ws.merge_cells(start_row=group_row, start_column=col, end_row=sub_row, end_column=col)
        cell = ws.cell(row=group_row, column=col, value=label)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border
        col += 1

    ws.row_dimensions[group_row].height = 60
    ws.row_dimensions[sub_row].height = 41.25

    # Data rows
    subject_by_id = {s["id"]: s for s in subjects}
    row = sub_row + 1
    for student in students:
        cell_no = ws.cell(row=row, column=1, value=student.get("class_number", ""))
        cell_no.font = data_font
        cell_no.alignment = center_nowrap
        cell_no.border = border
        cell_name = ws.cell(row=row, column=2, value=student.get("name", ""))
        cell_name.font = data_font
        cell_name.alignment = left
        cell_name.border = border
        student_subjects = {s["subject_id"]: s for s in student.get("subjects", [])}

        col = 3
        for subject in subjects:
            sub = student_subjects.get(subject["id"])
            offered = bool(sub and sub.get("offered", True))
            if sub:
                values = [
                    (sub.get("test1") or 0) + (sub.get("test2") or 0) + (sub.get("test3") or 0),
                    sub.get("exam") or 0,
                    sub.get("total") if offered else None,
                    sub.get("grade") if offered else None,
                    sub.get("average") if offered else None,
                    sub.get("position") if offered else None,
                ]
            else:
                values = [None] * 6
            for offset, value in enumerate(values):
                c = ws.cell(row=row, column=col + offset, value=value)
                c.font = data_font
                c.alignment = center_nowrap
                c.border = border
            col += 6

        summary_values = [student.get("total"), student.get("average"), student.get("position")]
        for offset, value in enumerate(summary_values):
            c = ws.cell(row=row, column=col + offset, value=value)
            c.font = data_font_bold
            c.alignment = center_nowrap
            c.border = border

        ws.row_dimensions[row].height = 48
        row += 1

    # Column widths (converted from Gemini's px sizing: 1 unit ≈ 7px)
    ws.column_dimensions["A"].width = 48 / 7  # 48px class no.
    max_name_len = max((len(str(s.get("name") or "")) for s in students), default=10)
    ws.column_dimensions["B"].width = max(18, max_name_len * 1.18 + 2)  # auto-fit names at 13pt
    for c in range(3, total_cols - 2):
        ws.column_dimensions[get_column_letter(c)].width = 44 / 7  # 44px score cols
    for c in range(total_cols - 2, total_cols + 1):
        ws.column_dimensions[get_column_letter(c)].width = 70 / 7  # 70px summary cols

    ws.freeze_panes = "C5"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = 66  # A2
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_title_rows = "1:4"

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


@scoresrouter.get("/term-sheet-excel/{class_id}")
def export_term_sheet_excel(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    data = score_service.get_class_results(db=db, class_id=class_id, current_user=current_user)
    xlsx_bytes = _build_term_sheet_workbook(data)

    class_name = (data.get("class_name") or "class").replace(" ", "_")
    return StreamingResponse(
        iter([xlsx_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{class_name}_term_sheet.xlsx"'
        },
    )
