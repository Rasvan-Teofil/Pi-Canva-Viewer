from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Playlist(Base):
    __tablename__ = "playlists"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    entries: Mapped[list["PlaylistEntry"]] = relationship(
        back_populates="playlist", cascade="all, delete-orphan", passive_deletes=True,
        order_by="PlaylistEntry.position",
    )


class PlaylistEntry(Base):
    __tablename__ = "playlist_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String)  # image / video / canva / web_embed / verse_board
    label: Mapped[str] = mapped_column(String, default="")
    media_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    playlist: Mapped[Playlist] = relationship(back_populates="entries")
    media: Mapped["MediaAsset | None"] = relationship()


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, default="")
    room: Mapped[str | None] = mapped_column(String, nullable=True)
    location: Mapped[str | None] = mapped_column(String, nullable=True)  # z. B. Space, Pilgrams
    status: Mapped[str] = mapped_column(String, default="pending")  # pending / approved / disabled
    token_hash: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    ip: Mapped[str | None] = mapped_column(String, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    config_version: Mapped[int] = mapped_column(Integer, default=0)
    agent_version: Mapped[str | None] = mapped_column(String, nullable=True)
    nav_hide_s: Mapped[int] = mapped_column(Integer, default=3)
    rotation_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    screenshot_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_playlist_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("playlists.id", ondelete="SET NULL"), nullable=True
    )
    active_playlist_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_schedule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    items: Mapped[list["PlaylistItem"]] = relationship(
        back_populates="device", cascade="all, delete-orphan", passive_deletes=True,
        order_by="PlaylistItem.position", foreign_keys="PlaylistItem.device_id",
    )
    default_playlist: Mapped[Playlist | None] = relationship(foreign_keys=[default_playlist_id])
    schedule: Mapped["Schedule | None"] = relationship(
        back_populates="device", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )
    content_schedules: Mapped[list["ContentSchedule"]] = relationship(
        back_populates="device", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ContentSchedule.id",
    )


class PlaylistItem(Base):
    """Legacy per-device playlist items (kept for backwards-compatible migration)."""
    __tablename__ = "playlist_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String)  # image / video / canva / web_embed / verse_board
    label: Mapped[str] = mapped_column(String, default="")
    media_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id", ondelete="RESTRICT"), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    device: Mapped[Device] = relationship(back_populates="items", foreign_keys=[device_id])
    media: Mapped["MediaAsset | None"] = relationship()


class MediaAsset(Base):
    __tablename__ = "media_assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String)
    mime: Mapped[str] = mapped_column(String)
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String, unique=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    folder: Mapped[str] = mapped_column(String, default="", server_default="")
    status: Mapped[str] = mapped_column(String, default="ready", server_default="ready")  # ready / processing / error
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumb_path: Mapped[str | None] = mapped_column(String, nullable=True)  # relativ zu media_dir, z. B. thumbs/12.jpg
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MediaFolder(Base):
    __tablename__ = "media_folders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Schedule(Base):
    """HDMI-CEC TV Ein/Aus Zeitplan pro Gerät."""
    __tablename__ = "schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), unique=True)
    tv_on: Mapped[str] = mapped_column(String, default="07:30")
    tv_off: Mapped[str] = mapped_column(String, default="21:00")
    days: Mapped[str] = mapped_column(String, default="1-5")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    device: Mapped[Device] = relationship(back_populates="schedule")


class ContentSchedule(Base):
    """Wöchentlicher Content-Zeitplan: weist einem Raum zeitgesteuert eine Playlist zu."""
    __tablename__ = "content_schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String, default="", server_default="")
    days: Mapped[str] = mapped_column(String, default="1-5")
    start_time: Mapped[str] = mapped_column(String, default="09:00")
    end_time: Mapped[str] = mapped_column(String, default="13:00")
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")

    device: Mapped[Device] = relationship(back_populates="content_schedules")
    playlist: Mapped[Playlist] = relationship()
