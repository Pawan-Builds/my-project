from __future__ import annotations

from sqlalchemy import create_engine, inspect

from app.config import GitHubSettings
from app.db import Base, GitHubBuildEventOutbox


def test_build_event_outbox_table_is_registered_with_dispatch_fields():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        inspector = inspect(engine)
        assert "github_build_event_outbox" in inspector.get_table_names()
        columns = {column["name"] for column in inspector.get_columns("github_build_event_outbox")}
        assert {
            "delivery_id", "payload_json", "status", "attempts", "available_at",
            "claimed_until", "delivered_at", "last_error", "created_at",
        } <= columns
    finally:
        engine.dispose()


def test_outbox_has_composite_dispatch_indexes_and_delivery_foreign_key():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        inspector = inspect(engine)
        indexes = {index["name"] for index in inspector.get_indexes("github_build_event_outbox")}
        assert "ix_github_build_outbox_ready" in indexes
        assert "ix_github_build_outbox_claim" in indexes
        foreign_keys = inspector.get_foreign_keys("github_build_event_outbox")
        assert any(
            fk["referred_table"] == "github_webhook_deliveries"
            and fk["constrained_columns"] == ["delivery_id"]
            for fk in foreign_keys
        )
    finally:
        engine.dispose()


def test_outbox_delivery_id_is_the_primary_key():
    primary_keys = [column.name for column in GitHubBuildEventOutbox.__table__.primary_key.columns]
    assert primary_keys == ["delivery_id"]


def test_pipeline_service_url_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("PIPELINE_SERVICE_URL", "http://pipeline-service:8000/")
    settings = GitHubSettings.from_env()
    assert settings.pipeline_service_url == "http://pipeline-service:8000"
