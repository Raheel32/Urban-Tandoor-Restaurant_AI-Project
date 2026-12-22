"""Non-CRUD endpoints: semantic search, live availability, reindex, health."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from pymongo.database import Database

from ..availability import branch_availability
from ..db import get_db
from ..embeddings import get_embedder, sync_documents
from ..search import search_documents
from .auth import need

router = APIRouter()


class SearchHit(BaseModel):
    doc_id: str
    doc_type: str
    score: float
    content: str
    metadata: dict = {}


class SearchResponse(BaseModel):
    query: str
    engine: str
    results: list[SearchHit]


class AvailabilityItem(BaseModel):
    menu_id: str
    item_name: str
    price_pkr: float | None = None
    enabled_for_order: str | None = None
    snapshot_max_portions: float | None = None
    live_max_portions: int | None = None
    availability: str


@router.get("/search", response_model=SearchResponse, tags=["Search"], summary="Semantic (meaning-based) search")
def semantic_search(q: str = Query(..., min_length=2, description="e.g. 'spicy chicken with rice'"),
                    k: int = Query(5, ge=1, le=20),
                    doc_type: str | None = Query(None, description="menu_item | deal | service_rule | allergen | ingredient"),
                    db: Database = Depends(get_db)):
    hits, engine = search_documents(db, get_embedder(), q, k, doc_type)
    return {"query": q, "engine": engine, "results": hits}


@router.get("/availability/{branch_id}", response_model=list[AvailabilityItem], response_model_exclude_none=True,
            tags=["Search"], summary="Live portions per menu item for one branch (computed from current stock)")
def availability(branch_id: str, menu_id: str | None = None, db: Database = Depends(get_db)):
    if db["branches"].find_one({"_id": branch_id}, {"_id": 1}) is None:
        raise HTTPException(404, f"branch '{branch_id}' not found")
    return branch_availability(db, branch_id, menu_id)


@router.post("/admin/reindex", tags=["Admin"], summary="Re-embed changed documents now (force=true re-embeds all)")
def reindex(force: bool = False, db: Database = Depends(get_db), _: dict = Depends(need("catalog.edit"))):
    return sync_documents(db, get_embedder(), force=force)


@router.api_route("/health", methods=["GET", "HEAD"], tags=["Admin"], summary="Is the API up and the database reachable?")
def health(db: Database = Depends(get_db)):
    db.command("ping")
    return {"status": "ok", "database": db.name,
            "documents": db["documents"].count_documents({}), "menu_items": db["menu_items"].count_documents({})}
