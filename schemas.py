"""Pydantic request schemas shared by the API routers."""
import re

from typing import Optional, List, Union, Any

from pydantic import BaseModel, Field, field_validator, model_validator

import auth

class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        clean = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean):
            raise ValueError("Invalid email format.")
        return clean

class RegisterRequest(BaseModel):
    timezone: Optional[str] = Field(None, max_length=50)
    email: str
    password: str = Field(..., min_length=1, max_length=256)
    full_name: Optional[str] = None

    @model_validator(mode="after")
    def validate_password_policy(self):
        problem = auth.validate_password_strength(self.password, self.email)
        if problem:
            raise ValueError(problem)
        return self

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        clean = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean):
            raise ValueError("Invalid email format.")
        return clean

class ToggleRequest(BaseModel):
    habit_id: int
    date: str  # YYYY-MM-DD
    notes: Optional[str] = None
    value: Optional[int] = None

class SelectedDomainItem(BaseModel):
    name: str
    category: str
    icon: Optional[str] = "🎯"
    color: Optional[str] = "#10b981"
    subtopics: List[str] = Field(default_factory=list)

class OnboardingCompleteRequest(BaseModel):
    display_name: str
    profession: Optional[str] = None
    bio: Optional[str] = None
    domains: List[SelectedDomainItem] = Field(..., min_length=1, max_length=10)

class HabitLogNoteRequest(BaseModel):
    habit_id: int
    date: str  # YYYY-MM-DD
    notes: Optional[str] = Field(None, max_length=255)

class HabitCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    category: str = Field("General", max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field("🎯", max_length=10)
    color: Optional[str] = Field("#10b981", max_length=20)
    daily_target: Optional[int] = Field(1, ge=1, le=100)
    display_order: Optional[int] = 0
    schedule_type: Optional[str] = Field(None, max_length=20)
    schedule_days: Optional[List[int]] = None
    weekly_target: Optional[int] = None

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.schedule_type is not None or self.schedule_days is not None or self.weekly_target is not None:
            import schedule
            try:
                schedule.normalize_schedule(self.schedule_type, self.schedule_days, self.weekly_target)
            except ValueError as exc:
                raise ValueError(str(exc))
        return self

class HabitUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    category: Optional[str] = Field(None, max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field(None, max_length=10)
    color: Optional[str] = Field(None, max_length=20)
    daily_target: Optional[int] = Field(None, ge=1, le=100)
    is_active: Optional[bool] = None
    display_order: Optional[int] = None
    schedule_type: Optional[str] = Field(None, max_length=20)
    schedule_days: Optional[List[int]] = None
    weekly_target: Optional[int] = None

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.schedule_type is not None:
            import schedule
            try:
                schedule.normalize_schedule(self.schedule_type, self.schedule_days, self.weekly_target)
            except ValueError as exc:
                raise ValueError(str(exc))
        return self

class NoteCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: Optional[str] = ""
    date: Optional[str] = None  # YYYY-MM-DD
    habit_id: Optional[int] = None
    tag: Optional[str] = None
    category: Optional[str] = "General"
    is_pinned: Optional[bool] = False

class NoteUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    content: Optional[str] = None
    date: Optional[str] = None  # YYYY-MM-DD
    habit_id: Optional[int] = None
    tag: Optional[str] = None
    category: Optional[str] = None
    is_pinned: Optional[bool] = None

class SettingsUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(None, max_length=100)
    profession: Optional[str] = Field(None, max_length=100)
    bio: Optional[str] = Field(None, max_length=255)
    timezone: Optional[str] = Field(None, max_length=50)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v):
        if v is None:
            return v
        import timeutil
        if not timeutil.is_valid_timezone(v.strip()):
            raise ValueError("Unknown timezone. Use an IANA name such as 'Asia/Kolkata' or 'America/New_York'.")
        return v.strip()

    daily_hour_target: Optional[Union[int, float]] = Field(None, ge=1, le=24)
    theme_preference: Optional[str] = Field(None, max_length=20)
    notifications_enabled: Optional[bool] = None
    reminders_enabled: Optional[bool] = None
    reminder_time: Optional[str] = Field(None, max_length=5)
    weekly_summary_enabled: Optional[bool] = None

    @field_validator("reminder_time")
    @classmethod
    def validate_reminder_time(cls, v):
        if v is None:
            return v
        import reminders
        if not reminders.valid_time(v):
            raise ValueError("Reminder time must be in 24-hour HH:MM format, e.g. 20:00.")
        return v

class WeeklyGoalsUpdateRequest(BaseModel):
    goals: Optional[List[Any]] = None
    weekly_goals: Optional[List[Any]] = None


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., max_length=255)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)
    new_password: str = Field(..., min_length=1, max_length=256)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=200)


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)
    confirm: str = Field(..., max_length=20)


class FreezeRequest(BaseModel):
    date: str = Field(..., max_length=10)  # YYYY-MM-DD
