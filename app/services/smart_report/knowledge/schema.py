"""Typed contracts for reusable medical knowledge.

These models intentionally contain no patient identifiers or patient result fields.
"""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class SourceType(str, Enum):
    TERMINOLOGY = "TERMINOLOGY"
    STANDARD = "STANDARD"
    GUIDELINE = "GUIDELINE"
    REFERENCE = "REFERENCE"
    API = "API"
    INTERNAL_REVIEWED = "INTERNAL_REVIEWED"


class ContentUsePolicy(str, Enum):
    LINK_ONLY = "LINK_ONLY"
    METADATA_ONLY = "METADATA_ONLY"
    SHORT_EXCERPT = "SHORT_EXCERPT"
    FULL_TEXT_ALLOWED = "FULL_TEXT_ALLOWED"
    INTERNAL_LICENSED = "INTERNAL_LICENSED"


class ReviewStatus(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class KnowledgeSourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=2, max_length=120)
    source_name: str = Field(min_length=2, max_length=300)
    publisher: str | None = None
    source_type: SourceType
    base_url: HttpUrl | None = None
    license_name: str | None = None
    license_url: HttpUrl | None = None
    attribution_text: str | None = None
    permitted_use: ContentUsePolicy = ContentUsePolicy.LINK_ONLY
    content_use_allowed: bool = False
    requires_attribution: bool = True


class TestConceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canonical_name: str = Field(min_length=1, max_length=500)
    description: str | None = None
    category: str | None = None
    specimen: str | None = None
    loinc_code: str | None = Field(default=None, max_length=80)
    loinc_display: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class ProfileConceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canonical_name: str = Field(min_length=1, max_length=500)
    description: str | None = None
    category: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str
    external_id: str | None = None
    title: str = Field(min_length=1, max_length=1000)
    canonical_url: HttpUrl | None = None
    document_type: str = "TEST_REFERENCE"
    language_code: str = "en"
    version_label: str | None = None
    published_at: date | None = None
    review_status: ReviewStatus = ReviewStatus.PENDING_REVIEW
    content_use_policy: ContentUsePolicy = ContentUsePolicy.LINK_ONLY
    content_use_allowed: bool = False
    attribution_text: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("content_use_allowed")
    @classmethod
    def validate_content_permission(cls, allowed: bool, info):
        policy = info.data.get("content_use_policy", ContentUsePolicy.LINK_ONLY)
        if allowed and policy not in {
            ContentUsePolicy.SHORT_EXCERPT,
            ContentUsePolicy.FULL_TEXT_ALLOWED,
            ContentUsePolicy.INTERNAL_LICENSED,
        }:
            raise ValueError("This content-use policy does not permit stored reusable content.")
        return allowed


class KnowledgeChunkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    chunk_index: int = Field(ge=0)
    section_title: str | None = None
    content: str = Field(min_length=1)
    language_code: str = "en"
    review_status: ReviewStatus = ReviewStatus.PENDING_REVIEW
    content_use_allowed: bool = False
    is_embeddable: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("is_embeddable")
    @classmethod
    def embedding_requires_permission(cls, embeddable: bool, info):
        if embeddable:
            if info.data.get("review_status") != ReviewStatus.APPROVED:
                raise ValueError("Only approved knowledge chunks can be embedded.")
            if not info.data.get("content_use_allowed", False):
                raise ValueError("Content-use permission is required before embedding.")
        return embeddable
