"""
/reports - read-only numbers for managers (permission reports.view). The calculations live in app/reports.py.

    GET /reports                                  the list of reports
    GET /reports/{name}?branch_id=&date_from=&date_to=          JSON: {"from", "to", "rows", "totals", ...}
    GET /reports/{name}?...&format=csv            the rows as a CSV file (opens in Excel / Google Sheets)

    names: sales, items, slow_items, orders, busy, reservations, approvals, days, staff, stock, wastage, purchases, usage,
           food_cost
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pymongo.database import Database

from .. import reports as svc
from ..db import get_db
from .auth import branch_filter, need

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("", summary="Which reports exist")
def list_reports(_: dict = Depends(need("reports.view"))):
    return svc.REPORTS


@router.get("/{name}", summary="Run a report (JSON, or CSV with format=csv)")
def run(name: str, branch_id: str | None = None,
        date_from: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Default: 6 days before date_to"),
        date_to: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Default: today"),
        format: str = Query("json", pattern="^(json|csv)$"),
        user: dict = Depends(need("reports.view")), db: Database = Depends(get_db)):
    branch_id = branch_filter(user, branch_id)
    try:
        result = svc.run(db, name, branch_id=branch_id, date_from=date_from, date_to=date_to)
    except svc.ReportError as exc:
        raise HTTPException(404 if "Unknown report" in str(exc) else 422, str(exc))
    if format == "csv":
        filename = f"{name}_{result['from']}_{result['to']}.csv"
        return Response(svc.to_csv(result["rows"]), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    return result
