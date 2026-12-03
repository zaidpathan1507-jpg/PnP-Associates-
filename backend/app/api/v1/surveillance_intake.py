from base64 import b64decode
from binascii import Error as Base64Error
from datetime import date
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Request
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024
MAX_ENCODED_BYTES = 4 * ((MAX_SCREENSHOT_BYTES + 2) // 3)
MAX_REQUEST_BYTES = MAX_ENCODED_BYTES + 16_384
MAX_IMAGE_PIXELS = 24_000_000
ALLOWED_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


class SurveillanceIntake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessor_id: UUID
    zed_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    surveillance_date: date
    completion_status: Literal["pending", "in_progress", "completed"]
    outcome: Literal["full", "nc"] | None = None
    screenshot_base64: str = Field(min_length=1, max_length=MAX_ENCODED_BYTES, repr=False)

    @model_validator(mode="after")
    def completed_outcome(self):
        if self.outcome is not None and self.completion_status != "completed":
            raise ValueError("Select completed before recording an outcome.")
        return self


async def read_json(request: Request, schema, max_bytes: int, invalid_message: str,
                    *, too_large: str = "The screenshot must be 5 MB or smaller."):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(415, "Use JSON to submit the surveillance record.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_bytes:
            raise HTTPException(413, too_large)
        body.extend(chunk)
    try:
        return schema.model_validate_json(body)
    except ValidationError as error:
        raise HTTPException(422, invalid_message) from error


async def parse_intake(request: Request) -> SurveillanceIntake:
    return await read_json(request, SurveillanceIntake, MAX_REQUEST_BYTES, "Check the surveillance form fields.")


def read_screenshot(encoded: str) -> tuple[bytes, str]:
    try:
        content = b64decode(encoded, validate=True)
    except (Base64Error, ValueError) as error:
        raise HTTPException(422, "The screenshot data could not be read.") from error
    if len(content) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(413, "The screenshot must be 5 MB or smaller.")
    try:
        with Image.open(BytesIO(content), formats=list(ALLOWED_FORMATS)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS or getattr(image, "is_animated", False):
                raise HTTPException(422, "Use a still image no larger than 24 megapixels.")
            content_type = ALLOWED_FORMATS[image.format]
            image.verify()
        with Image.open(BytesIO(content), formats=list(ALLOWED_FORMATS)) as image:
            image.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as error:
        raise HTTPException(422, "Upload a valid PNG, JPEG or WebP screenshot.") from error
    return content, content_type
