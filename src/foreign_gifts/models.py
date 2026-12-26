"""Pydantic schemas for gift records, shared across the extraction pipeline."""

from typing import Literal

from pydantic import BaseModel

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


class DonorDetails(BaseModel):
    donor_name: str
    donor_title: str
    donor_country: str


class RecipientDetails(BaseModel):
    recipient_name: str
    recipient_title: str


class GiftClassification(BaseModel):
    gift_type: Literal[*GIFT_TYPES]
    other_types: list[Literal[*GIFT_TYPES]]
    items: list[str]
    materials: list[str]
    unusual_score: Literal[1, 2, 3, 4, 5]
    unusual_reason: str
