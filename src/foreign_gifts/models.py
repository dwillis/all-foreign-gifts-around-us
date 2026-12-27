"""Pydantic schemas for gift records, shared across the extraction pipeline."""

from typing import Literal, Self

from pydantic import BaseModel, model_validator

from foreign_gifts.pipeline.gift_types import GIFT_TYPES


class GiftRecord(BaseModel):
    name_and_title: str
    gift_description: str
    received: str
    estimated_value: str
    disposition: str
    foreign_donor: str
    circumstances: str


class GiftRecordList(BaseModel):
    gifts: list[GiftRecord]


class _EnrichmentDetails(BaseModel):
    @model_validator(mode="after")
    def require_information(self) -> Self:
        if not any(value.strip() for _, value in self):
            raise ValueError("No usable enrichment details")
        return self


class DonorDetails(_EnrichmentDetails):
    donor_name: str
    donor_title: str
    donor_country: str


class RecipientDetails(_EnrichmentDetails):
    recipient_name: str
    recipient_title: str


class GiftClassification(BaseModel):
    gift_type: Literal[*GIFT_TYPES]
    other_types: list[Literal[*GIFT_TYPES]]
    items: list[str]
    materials: list[str]
    unusual_score: Literal[1, 2, 3, 4, 5]
    unusual_reason: str
