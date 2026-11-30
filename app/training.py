"""Opt-in intentionally vulnerable exercises; synthetic read-only DB only."""
from fastapi import Request, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from .db import connect
from .security import COOKIE

def register_training(app, cfg, DB, current, record):
    _, Training = connect(cfg.training_database_url)

    def identity(request):
        with DB() as db:
            row = current(db, request.cookies.get(COOKIE))
            return row[1].username if row else None

    @app.get("/training/search")
    def search(request: Request, q: str = Query("", max_length=100)):
        try:
            name = identity(request)
            if not name:
                record(request, "access_denied", "failure", 401, reason="session_required")
                return JSONResponse({"error": "login required"}, 401)
            # INTENTIONALLY UNSAFE: separate SELECT-only role, synthetic database.
            with Training.begin() as db:
                db.execute(text("SET TRANSACTION READ ONLY"))
                db.execute(text("SET LOCAL statement_timeout = '1500ms'"))
                rows = db.execute(text("SELECT id, label FROM demo_items WHERE label LIKE '%" + q + "%' LIMIT 30")).mappings().all()
                result = [dict(r) for r in rows]
            record(request, "training_search", "success", 200, name)
            return {"items": result}
        except SQLAlchemyError:
            record(request, "service_error", "unknown", 503, reason="training_query_error")
            return JSONResponse({"error": "training query failed"}, 503)

    @app.get("/training/notes/{note_id}")
    def note(request: Request, note_id: int):
        try:
            name = identity(request)
            if not name:
                record(request, "access_denied", "failure", 401, reason="session_required")
                return JSONResponse({"error": "login required"}, 401)
            # INTENTIONALLY UNSAFE: missing object ownership check on synthetic records only.
            with Training() as db:
                row = db.execute(text("SELECT id, owner_name, body FROM demo_notes WHERE id = :id"), {"id": note_id}).mappings().first()
                result = dict(row) if row else None
            record(request, "training_note_read", "success" if result else "unknown", 200 if result else 404, name)
            return result if result else JSONResponse({"error": "not found"}, 404)
        except SQLAlchemyError:
            record(request, "service_error", "unknown", 503, reason="training_query_error")
            return JSONResponse({"error": "training query failed"}, 503)
