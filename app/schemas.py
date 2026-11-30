from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator

EntryType = Literal['return', 'reversal', 'adjustment']


class OrderCreate(BaseModel):
    order_number: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=1)
    subcontractor: str = Field(min_length=1)
    total_quantity: int = Field(gt=0)
    due_date: date


class DispatchCreate(BaseModel):
    challan_number: str = Field(min_length=1, max_length=80)
    quantity: int = Field(gt=0)
    notes: str | None = None


class ReturnCreate(BaseModel):
    accepted_quantity: int = Field(default=0, ge=0)
    rejected_quantity: int = Field(default=0, ge=0)
    rework_quantity: int = Field(default=0, ge=0)
    scrap_quantity: int = Field(default=0, ge=0)
    notes: str | None = None

    @model_validator(mode='after')
    def non_zero(self):
        if sum((self.accepted_quantity, self.rejected_quantity, self.rework_quantity, self.scrap_quantity)) <= 0:
            raise ValueError('at least one return quantity must be greater than zero')
        return self


class ReversalCreate(BaseModel):
    original_entry_id: int = Field(gt=0)
    notes: str | None = None


class AdjustmentCreate(BaseModel):
    original_entry_id: int = Field(gt=0)
    quantity: int | None = None
    accepted_quantity: int = 0
    rejected_quantity: int = 0
    rework_quantity: int = 0
    scrap_quantity: int = 0
    notes: str | None = None

    @model_validator(mode='after')
    def has_adjustment(self):
        values = [self.quantity] if self.quantity is not None else [self.accepted_quantity, self.rejected_quantity, self.rework_quantity, self.scrap_quantity]
        if sum(abs(value) for value in values) == 0:
            raise ValueError('adjustment must change at least one quantity')
        return self


class ErrorResponse(BaseModel):
    detail: str
