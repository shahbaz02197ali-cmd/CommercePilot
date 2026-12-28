from pydantic import BaseModel, Field


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=2, max_length=240)
    description: str = Field(default="", max_length=10000)
    price: float = Field(gt=0, allow_inf_nan=False)
    cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    currency: str = Field(default="USD", min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    quantity: int = Field(default=0, ge=0)
    status: str = Field(default="draft", pattern="^(draft|active)$")


class ProductPatch(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=100)
    title: str | None = Field(default=None, min_length=2, max_length=240)
    description: str | None = Field(default=None, max_length=10000)
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Za-z]{3}$")
    quantity: int | None = Field(default=None, ge=0)
    status: str | None = Field(default=None, pattern="^(draft|active|archived)$")

    def changes(self) -> dict[str, object]:
        return self.model_dump(exclude_unset=True, exclude_none=True)
