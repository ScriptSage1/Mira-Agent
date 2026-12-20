"""Student portal API. Reads only ``PublishedResult`` snapshots owned by the signed-in student."""
from __future__ import annotations

from ..feedback import public_feedback

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Page, PublishedResult, StoredFile, Submission, User
from ..pipeline.render import render_page_png_cached
from ..security import require_student, student_record_for
from ..storage import read_bytes

router = APIRouter(prefix="/api/student", tags=["student"])


def _own_result(db: Session, rid: str, user: User) -> PublishedResult:
    st = student_record_for(db, user)
    pr = db.get(PublishedResult, rid)
    # Same 404 for "missing", "someone else's" and "withdrawn" so nothing leaks.
    if pr is None or pr.student_id != st.id or pr.withdrawn:
        raise HTTPException(404, "Result not found.")
    return pr


@router.get("/results")
def my_results(user: User = Depends(require_student), db: Session = Depends(get_db)):
    st = student_record_for(db, user)
    rows = db.scalars(select(PublishedResult).where(PublishedResult.student_id == st.id,
                                                    PublishedResult.withdrawn.is_(False))
                      .order_by(PublishedResult.published_at.desc()))
    return [{"id": r.id, "exam": r.snapshot["exam"], "total": r.total, "max_total": r.max_total,
             "published_at": r.published_at.isoformat()} for r in rows]


@router.get("/results/{rid}")
def my_result(rid: str, user: User = Depends(require_student), db: Session = Depends(get_db)):
    pr = _own_result(db, rid, user)
    result = {"id": pr.id, "published_at": pr.published_at.isoformat(), **pr.snapshot}
    for question in result["questions"]:
        for item in [question, *question["criteria"]]:
            item["feedback"] = public_feedback(item["feedback"])
    return result


@router.get("/results/{rid}/pages/{index}.png")
def result_page(rid: str, index: int, dpi: int = Query(110, ge=50, le=200), user: User = Depends(require_student),
                db: Session = Depends(get_db)):
    pr = _own_result(db, rid, user)
    sub = db.get(Submission, pr.submission_id)
    page = db.scalar(select(Page).where(Page.submission_id == pr.submission_id, Page.index == index))
    if sub is None or page is None:
        raise HTTPException(404, "Page not found.")
    try:
        data = read_bytes(sub.file)
    except FileNotFoundError:
        raise HTTPException(410, "The answer sheet is no longer stored (retention policy).")
    png = render_page_png_cached(data, sub.file.storage_key, index, page.rotation_correction, dpi)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/results/{rid}/annotated.pdf")
def result_pdf(rid: str, download: bool = False, user: User = Depends(require_student),
               db: Session = Depends(get_db)):
    pr = _own_result(db, rid, user)
    if not pr.annotated_file_id:
        raise HTTPException(404, "No annotated copy.")
    try:
        data = read_bytes(db.get(StoredFile, pr.annotated_file_id))
    except FileNotFoundError:
        raise HTTPException(410, "The annotated copy is no longer stored (retention policy).")
    disp = "attachment" if download else "inline"
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'{disp}; filename="answer_sheet_annotated.pdf"',
                             "Cache-Control": "private, no-store"})
