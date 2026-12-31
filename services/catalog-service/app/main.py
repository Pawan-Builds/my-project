import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from platform_common.observability import ObservabilityMiddleware
from app.catalog import CATALOG_VERSION, get_catalog_item, list_catalog

app = FastAPI(
    title="BYOC Catalogue Service",
    version="0.1.0",
    description="Public generic catalogue. It never returns a customer's paid architecture or execution plan.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.add_middleware(ObservabilityMiddleware, service_name="catalog-service", version="0.36.0")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "catalog-service"}


@app.get("/ready")
def readiness() -> dict:
    return {"status": "ready", "service": "catalog-service"}


@app.get("/v1/catalog")
def catalog(category: str = Query(default="all", pattern="^(all|build|identify|adapt)$")) -> dict:
    return {"catalog_version": CATALOG_VERSION, "items": list_catalog(category)}


@app.get("/v1/catalog/{item_id}")
def catalog_item(item_id: str) -> dict:
    item = get_catalog_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Catalogue item not found")
    return {"catalog_version": CATALOG_VERSION, "item": item}
