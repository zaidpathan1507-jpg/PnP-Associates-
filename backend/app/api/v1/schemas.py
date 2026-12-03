from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field, SecretStr, StringConstraints

LoginID = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
PhoneNumber = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{7,15}$")]


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)] = Field(
        validation_alias=AliasChoices("email", "login_id"),
    )
    password: SecretStr = Field(min_length=1, max_length=128)


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: FullName
    email: EmailStr = Field(max_length=254)
    password: SecretStr = Field(min_length=12, max_length=128)


class AdministratorCreate(AccountCreate):
    login_id: LoginID


class AssessorRegistration(AccountCreate):
    phone: PhoneNumber | None = None


class AssessorCreate(AssessorRegistration):
    phone: PhoneNumber
    assessor_id: LoginID
    active: bool


class AccountStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


class AccountView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    login_id: str
    full_name: str
    role: Literal["administrator", "assessor"]


class AssessorView(AccountView):
    phone: str | None
    email: str
    active: bool
    registration_pending: bool


class RegistrationReceipt(BaseModel):
    login_id: str


class SessionView(BaseModel):
    user: AccountView
    expires_at: datetime


class SurveillanceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    assessor_id: UUID
    zed_id: str
    company: str | None
    date: date
    status: str
    location: str | None
    uploaded_at: datetime | None
    original_screenshot_id: UUID | None
    ocr_confidence: Decimal | None
    verification_status: Literal["pending", "verified", "rejected"]
    outcome: Literal["full", "nc"] | None


class SurveillanceDetail(SurveillanceView):
    screenshots: list[UUID]


class SurveillanceRow(SurveillanceView):
    assessor_name: str
    assessor_login_id: str


class SurveillancePage(BaseModel):
    rows: list[SurveillanceRow]
    total: int


class SurveillanceAssessor(BaseModel):
    id: UUID
    full_name: str
    login_id: str


class SurveillanceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zed_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")] | None = None
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")] | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]+$")] | None = None
    surveillance_date: date | None = None
    outcome: Literal["nc", "full"] | None = None


class PaymentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    assessor_id: UUID | None
    worker_id: UUID | None
    reference: str
    payment_method: str | None
    amount: Decimal
    currency: str
    date: date
    status: str
    assignment_id: UUID | None
    invoice_id: UUID | None
