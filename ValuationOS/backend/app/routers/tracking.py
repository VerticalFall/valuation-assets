"""自选公司、研究假设和只追加的复核记录。"""
from fastapi import APIRouter

from ..services import tracking

router = APIRouter(prefix="/tracking", tags=["tracking"])


@router.get("/summary")
def summary():
    return tracking.board(summary_only=True)


@router.get("/reports/{report_id}/suggestions")
def suggestions(report_id: str, snapshot_id: int):
    return tracking.suggestions(report_id, snapshot_id)


@router.get("/watches")
def watches():
    return tracking.board()


@router.post("/watches")
def follow(data: tracking.Watch):
    return tracking.add_watch(data)


@router.patch("/watches/{watch_id}")
def archive_watch(watch_id: int, data: tracking.Archive):
    return tracking.archive("watches", watch_id, data.archived)


@router.post("/watches/{watch_id}/seen")
def seen(watch_id: int, data: tracking.ReportRef):
    return tracking.mark_seen(watch_id, data)


@router.post("/watches/{watch_id}/theses")
def add_thesis(watch_id: int, data: tracking.Thesis):
    return tracking.add_thesis(watch_id, data)


@router.patch("/theses/{thesis_id}")
def archive_thesis(thesis_id: int, data: tracking.Archive):
    return tracking.archive("theses", thesis_id, data.archived)


@router.post("/theses/{thesis_id}/reviews")
def add_review(thesis_id: int, data: tracking.Review):
    return tracking.add_review(thesis_id, data)
