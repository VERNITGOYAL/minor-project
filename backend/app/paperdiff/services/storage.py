"""Supabase/PostgreSQL persistence with an offline JSON fallback."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from app.paperdiff.config import Settings, get_settings

logger = logging.getLogger(__name__)

TABLES = {
    "discovery": "discovery_runs",
    "profile": "paper_profiles",
    "gaps": "gap_analyses",
    "graph": "knowledge_graphs",
}


class StorageService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.backend = "local"
        self._client: Any = None
        if self.settings.supabase_enabled:
            self._init_supabase()

    def _init_supabase(self) -> None:
        try:
            from supabase import create_client  # type: ignore
        except ImportError:
            logger.warning("SUPABASE configured but 'supabase' package is not installed; using local JSON store.")
            return
        try:
            self._client = create_client(self.settings.supabase_url, self.settings.supabase_key)
            self.backend = "supabase"
            logger.info("Supabase persistence enabled")
        except Exception as exc:
            logger.warning("Could not initialize Supabase (%s); using local JSON store", exc)

    def save(self, kind: str, id_value: str, payload: dict[str, Any]) -> bool:
        record_id = self._safe_id(id_value)
        if self.backend == "supabase":
            try:
                self._client.table(TABLES[kind]).upsert(
                    {
                        "id": record_id,
                        "payload": payload,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                ).execute()
                return True
            except Exception as exc:
                logger.warning("Supabase save failed for %s/%s: %s", kind, record_id, exc)
                return False
        try:
            directory = self.settings.data_dir / f"{kind}_store"
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / f"{record_id}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
            )
            temporary.replace(target)
            return True
        except OSError as exc:
            logger.warning("Local save failed for %s/%s: %s", kind, record_id, exc)
            return False

    def get(self, kind: str, id_value: str) -> Optional[dict[str, Any]]:
        record_id = self._safe_id(id_value)
        if self.backend == "supabase":
            try:
                result = (
                    self._client.table(TABLES[kind])
                    .select("*")
                    .eq("id", record_id)
                    .maybe_single()
                    .execute()
                )
                data = getattr(result, "data", None)
                if not data:
                    return None
                return data.get("payload") or data
            except Exception as exc:
                logger.warning("Supabase read failed for %s/%s: %s", kind, record_id, exc)
                return None
        path = self.settings.data_dir / f"{kind}_store" / f"{record_id}.json"
        try:
            if not path.is_file():
                return None
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Local read failed for %s/%s: %s", kind, record_id, exc)
            return None

    @staticmethod
    def _safe_id(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]", "_", value)[:120] or "unknown"


@lru_cache(maxsize=1)
def get_storage() -> StorageService:
    return StorageService()
