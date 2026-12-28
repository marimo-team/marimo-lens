"""The base model for values that cross the browser transport."""

from __future__ import annotations

from typing import Any, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationInfo,
    model_validator,
)
from pydantic.alias_generators import to_camel


class TransportModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        extra="ignore",
        frozen=True,
        populate_by_name=True,
        strict=True,
    )

    @model_validator(mode="after")
    def _optional_browser_fields(self, info: ValidationInfo) -> Self:
        if info.context == "browser":
            for name in self.model_fields_set:
                field = type(self).model_fields[name]
                if getattr(self, name) is None and field.default is None:
                    raise ValueError(
                        f"Omit {field.alias or name!r} when it has no value."
                    )
        return self


def dump_model(model: BaseModel) -> dict[str, Any]:
    """Return one browser-shaped mapping from a validated model."""

    return model.model_dump(
        by_alias=True,
        exclude_none=True,
        mode="json",
    )
