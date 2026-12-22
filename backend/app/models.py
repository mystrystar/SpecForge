from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from .schema import COLUMNS

Cell = str | int | float | None
Row = dict[str, Cell]
Table = list[list[str | None]]


class Page(BaseModel):
    number: PositiveInt
    text: str
    tables: list[Table]


class Fact(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    value: str | int | float
    page: PositiveInt
    method: Literal["table", "regex", "metadata", "derived"]
    evidence: str = Field(min_length=1)


class Catalog(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    products: list[Row] = Field(min_length=1)
    sources: list[Row] = Field(min_length=1)
    documents: list[Row] = Field(min_length=1)
    modes: list[Row]
    issues: list[Row]

    @model_validator(mode="after")
    def verify_links(self) -> Catalog:
        ids = {p["product_id"] for p in self.products}
        if None in ids or len(ids) != len(self.products):
            raise ValueError("Product IDs must be nonempty and unique")
        pages = {(d["product_id"], d["source_file"], d["page"]) for d in self.documents}
        for table, records in (
            ("Products", self.products),
            ("Sources", self.sources),
            ("Documents", self.documents),
            ("Mode_Specs", self.modes),
            ("Data_Quality", self.issues),
        ):
            for row in records:
                if row.keys() - set(COLUMNS[table]):
                    raise ValueError(f"Unknown field in {table}")
                if table != "Data_Quality" and row["product_id"] not in ids:
                    raise ValueError(f"Unknown product in {table}")
        for row in self.modes + self.sources:
            if (row["product_id"], row["source_file"], row["page"]) not in pages:
                raise ValueError("Citation references a missing document page")
        return self


class JobResult(BaseModel):
    job_id: str
    download_url: str
    filename: str
    products: list[Row]
    issues: list[Row]
    source_count: int
    page_count: int
    mode_count: int
    expires_in_minutes: PositiveInt
