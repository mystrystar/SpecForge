from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
FILENAME = "Industrial_Edge_AI_Agent_Catalog.xlsx"
MIB = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_prefix="SPECFORGE_", extra="ignore"
    )
    max_pdf_mb: PositiveInt = 25
    max_batch_mb: PositiveInt = 200
    max_files: PositiveInt = 100
    max_pages: PositiveInt = 500
    max_zip_ratio: PositiveInt = 200
    job_ttl_minutes: PositiveInt = 60
    max_concurrent_jobs: PositiveInt = 2
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


settings = Settings()


def configure_logging() -> None:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s level=%(levelname)s logger=%(name)s %(message)s",
    )
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
