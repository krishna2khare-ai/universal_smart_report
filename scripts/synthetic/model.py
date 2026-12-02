"""Document model shared by the layout renderers and the answer-key writer.

A renderer places every Row on a physical page and records the page number on
the row; the answer key is then written from the placed rows, so the key's
page numbers are the pages the rows were actually drawn on.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from scripts.synthetic.catalog import Analyte


@dataclass
class Row:
    analyte: Analyte
    name: str
    value: str
    unit: str | None
    reference_range: str
    value_type: str
    emphasis: bool
    section_path: list[str]
    panel_any_of: list[str]
    page: int = 0


@dataclass
class Group:
    subheading: str | None
    rows: list[Row]


@dataclass
class Profile:
    heading: str
    groups: list[Group]


@dataclass
class Signer:
    name: str
    title: str


@dataclass
class Department:
    title: str
    profiles: list[Profile]
    certified_date: str
    certified_time: str
    signer: Signer
    qualitative_style: bool = False

    @property
    def rows(self) -> list[Row]:
        return [row for profile in self.profiles for group in profile.groups for row in group.rows]


@dataclass
class Patient:
    title: str
    name: str
    patient_id: str
    secondary_id: str | None
    age: str
    age_unit: str
    sex: str
    registered_date: str | None
    registered_time: str | None
    collected_date: str
    collected_time: str | None
    referred_by: str | None
    client_name: str | None

    @property
    def printed_name(self) -> str:
        return f"{self.title} {self.name}" if self.title else self.name


@dataclass
class Document:
    stem: str
    layout: str
    kind: str
    families: list[str]
    patient: Patient
    departments: list[Department]
    laboratory_name: str | None
    report_date: str
    force_signature_page: bool = False
    scanned_departments: set[int] = field(default_factory=set)
    page_count: int = 0
    page_departments: list[int] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)
    excluded_text: list[str] = field(default_factory=list)

    @property
    def rows(self) -> list[Row]:
        return [row for department in self.departments for row in department.rows]
