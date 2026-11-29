from datetime import datetime, date, timezone
from sqlalchemy import true as sa_true, false, Column, Integer, String, Boolean, Date, DateTime, ForeignKey, UniqueConstraint, Text, Index, desc
from sqlalchemy.orm import relationship
from database import Base
import schedule as schedule_module

def utc_now():
    return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(100), nullable=True)
    display_name = Column(String(100), nullable=True)
    profession = Column(String(100), nullable=True)
    bio = Column(String(255), nullable=True)
    onboarding_completed = Column(Boolean, default=False)
    tracking_start_date = Column(Date, nullable=True)
    timezone = Column(String(50), default="UTC")
    daily_hour_target = Column(Integer, default=8)
    theme_preference = Column(String(20), default="dark")
    notifications_enabled = Column(Boolean, default=True)
    weekly_goals = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    # Security: bumping token_version revokes every JWT issued before (logout-all, password change/reset)
    email_verified = Column(Boolean, nullable=False, default=False, server_default=false())
    email_verified_at = Column(DateTime, nullable=True)
    # "Continue with Google": stable Google account id; password_set is False for accounts created through Google
    google_sub = Column(String(64), unique=True, index=True, nullable=True)
    password_set = Column(Boolean, nullable=False, default=True, server_default=sa_true())
    # Email reminders (require a verified email); reminder_time is local "HH:MM"
    reminders_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    reminder_time = Column(String(5), nullable=False, default="20:00", server_default="20:00")
    last_reminder_date = Column(Date, nullable=True)
    # Monday-morning summary of last week (requires a verified email); last_summary_week = Monday already summarised
    weekly_summary_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    last_summary_week = Column(Date, nullable=True)
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    # Security: temporary account lockout after repeated failed logins (naive UTC)
    failed_login_count = Column(Integer, nullable=False, default=0, server_default="0")
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    habits = relationship("Habit", back_populates="user", cascade="all, delete-orphan")
    notes = relationship("Note", back_populates="user", cascade="all, delete-orphan", order_by="desc(Note.created_at)")

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "display_name": self.display_name or self.full_name or self.email.split("@")[0],
            "profession": self.profession,
            "bio": self.bio,
            "onboarding_completed": bool(self.onboarding_completed),
            "tracking_start_date": self.tracking_start_date.isoformat() if self.tracking_start_date else None,
            "timezone": self.timezone,
            "daily_hour_target": self.daily_hour_target or 8,
            "theme_preference": self.theme_preference or "dark",
            "notifications_enabled": bool(self.notifications_enabled),
            "weekly_goals": self.weekly_goals,
            "is_active": self.is_active,
            "email_verified": bool(self.email_verified),
            "reminders_enabled": bool(self.reminders_enabled),
            "reminder_time": self.reminder_time or "20:00",
            "weekly_summary_enabled": bool(self.weekly_summary_enabled),
            "created_at": self.created_at.isoformat() if self.created_at else None
        }

class Habit(Base):
    __tablename__ = "habits"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(100), nullable=False)
    category = Column(String(50), nullable=False, default="General")
    description = Column(String(255), nullable=True)
    subtopics = Column(Text, nullable=True)
    icon = Column(String(20), default="🎯")
    color = Column(String(20), default="#10b981")  # Emerald accent
    daily_target = Column(Integer, default=1)
    is_active = Column(Boolean, default=True)
    display_order = Column(Integer, default=0)
    activation_date = Column(Date, nullable=True)
    archived_at = Column(DateTime, nullable=True)
    # Schedule: 'daily' | 'weekdays' (schedule_days = "0,2,4", Mon=0) | 'weekly_count' (weekly_target = N per week)
    schedule_type = Column(String(20), nullable=False, default="daily", server_default="daily")
    schedule_days = Column(String(20), nullable=True)
    weekly_target = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    __table_args__ = (
        Index("ix_habits_user_active", "user_id", "is_active"),
    )

    # Relationships
    user = relationship("User", back_populates="habits")
    logs = relationship("HabitLog", back_populates="habit", cascade="all, delete-orphan", order_by="HabitLog.date")
    notes = relationship("Note", back_populates="habit")

    def get_subtopics_list(self):
        if self.subtopics:
            return [s.strip() for s in self.subtopics.split(",") if s.strip()]
        if self.description:
            return [t.strip() for t in self.description.split(",") if t.strip()]
        return [self.category]

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "subtopics": self.get_subtopics_list(),
            "icon": self.icon,
            "color": self.color,
            "daily_target": self.daily_target,
            "is_active": self.is_active,
            "display_order": self.display_order,
            "activation_date": self.activation_date.isoformat() if self.activation_date else None,
            "archived_at": self.archived_at.isoformat() if self.archived_at else None,
            "schedule_type": self.schedule_type or "daily",
            "schedule_days": schedule_module.parse_days(self.schedule_days),
            "weekly_target": self.weekly_target,
            "schedule_label": schedule_module.describe(self.schedule_type, self.schedule_days, self.weekly_target),
            "created_at": self.created_at.isoformat() if self.created_at else None
        }

class HabitLog(Base):
    __tablename__ = "habit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    completed = Column(Boolean, default=False, nullable=False)
    value = Column(Integer, default=1)
    notes = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    habit = relationship("Habit", back_populates="logs")
    user = relationship("User")

    __table_args__ = (
        UniqueConstraint('habit_id', 'date', name='uq_habit_date'),
        Index("ix_habit_logs_user_date", "user_id", "date"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "habit_id": self.habit_id,
            "date": self.date.isoformat() if self.date else None,
            "completed": self.completed,
            "value": self.value,
            "notes": self.notes
        }

class Note(Base):
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False, default="")
    date = Column(Date, nullable=False, index=True)
    tag = Column(String(100), nullable=True)
    category = Column(String(100), nullable=True, default="General")
    is_pinned = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    __table_args__ = (
        Index("ix_notes_user_date", "user_id", "date"),
    )

    # Relationships
    user = relationship("User", back_populates="notes")
    habit = relationship("Habit", back_populates="notes")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "habit_id": self.habit_id,
            "habit_name": self.habit.name if self.habit else None,
            "habit_color": self.habit.color if self.habit else None,
            "habit_icon": self.habit.icon if self.habit else None,
            "title": self.title,
            "content": self.content,
            "date": self.date.isoformat() if self.date else None,
            "tag": self.tag or (self.habit.name if self.habit else None),
            "category": self.category or (self.habit.category if self.habit else "General"),
            "is_pinned": bool(self.is_pinned),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }


class RateLimitEvent(Base):
    """One row per rate-limited attempt. Stored in the DB so limits survive restarts,
    work across multiple workers and on serverless platforms."""
    __tablename__ = "rate_limit_events"

    id = Column(Integer, primary_key=True)
    action = Column(String(50), nullable=False)
    identifier = Column(String(120), nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    __table_args__ = (
        Index("ix_rate_limit_lookup", "action", "identifier", "created_at"),
    )


class AuthToken(Base):
    """Single-use, expiring token for password reset / email verification (stored hashed)."""
    __tablename__ = "auth_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(30), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


class StreakFreeze(Base):
    """A day the user froze for a habit (sick day, travel...): neutral for streaks, excluded from percentages."""
    __tablename__ = "streak_freezes"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    __table_args__ = (
        UniqueConstraint("habit_id", "date", name="uq_streak_freeze_habit_date"),
    )
