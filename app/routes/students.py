import io

import openpyxl
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.students import StudentCreateSchema
from app.security import get_current_user
from app.services.classes import class_service
from app.services.students import student_service

studentrouter = APIRouter(prefix="/students", tags=["Students"])


@studentrouter.post("/")
def create_student(
    schema: StudentCreateSchema,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    class_obj = class_service.get_by_id(db, schema.class_id)
    if not class_service.can_manage_students(current_user, class_obj):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned form teacher or an administrator can add students",
        )
    db_student = student_service.create(db=db, schema=schema)
    return {
        "id": db_student.id,
        "name": db_student.name,
        "class_id": db_student.class_id,
        "class_number": db_student.class_number,
        "admission_number": db_student.admission_number,
        "gender": db_student.gender,
    }


@studentrouter.post("/bulk-upload")
async def bulk_upload_students(
    class_id: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    class_obj = class_service.get_by_id(db, class_id)
    if not class_service.can_manage_students(current_user, class_obj):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned form teacher or an administrator can add students",
        )

    filename = file.filename or ""
    if not (filename.endswith(".xlsx") or filename.endswith(".xls")):
        raise HTTPException(status_code=400, detail="Only Excel files (.xlsx, .xls) are supported")

    content = await file.read()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read the Excel file — make sure it is a valid .xlsx file")

    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise HTTPException(status_code=400, detail="The Excel file is empty")

    headers = [str(h).strip().lower() if h is not None else "" for h in rows[0]]
    if "name" not in headers:
        raise HTTPException(status_code=400, detail='Excel file must have a "name" column in the first row')

    name_col = headers.index("name")
    gender_col = headers.index("gender") if "gender" in headers else None

    names = []
    genders = []
    for row in rows[1:]:
        name_val = row[name_col] if len(row) > name_col else None
        gender_val = row[gender_col] if gender_col is not None and len(row) > gender_col else None
        names.append(str(name_val).strip() if name_val is not None else "")
        genders.append(str(gender_val).strip() if gender_val is not None else None)

    return student_service.bulk_upload(db=db, class_id=class_id, names=names, genders=genders)


@studentrouter.delete("/{student_id}")
def delete_student(
    student_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    student = student_service.get_by_id(db, student_id)
    class_obj = class_service.get_by_id(db, student.class_id)
    if not class_service.can_manage_students(current_user, class_obj):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned form teacher or an administrator can delete students",
        )
    student_service.delete(db=db, student_id=student_id)
    return {"message": "Student deleted successfully"}


@studentrouter.get("/class/{class_id}")
def get_students_by_class(
    class_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    class_obj = class_service.get_by_id(db, class_id)
    if not (
        class_service.can_manage_students(current_user, class_obj)
        or class_service.can_view_class_results(current_user, class_obj)
        or current_user.is_admin
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to students in this class",
        )
    students = student_service.fetch_by_class_id(db=db, class_id=class_id)
    return [
        {
            "id": student.id,
            "name": student.name,
            "class_number": student.class_number,
            "admission_number": student.admission_number,
            "gender": student.gender,
        }
        for student in students
    ]
