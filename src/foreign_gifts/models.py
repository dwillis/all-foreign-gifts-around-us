"""Pydantic schemas for gift records, shared across the extraction pipeline."""

from typing import Self

from pydantic import BaseModel, model_validator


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
