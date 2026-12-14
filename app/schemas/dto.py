from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class ScheduleOut(BaseModel):
    id: int
    category: str
    day_of_week: str
    time_range: str
    notes: str

    model_config = ConfigDict(from_attributes=True)


class SermonOut(BaseModel):
    id: int
    title: str
    preacher: str
    youtube_url: str
    youtube_video_id: str

    model_config = ConfigDict(from_attributes=True)


class ChurchPublicOut(BaseModel):
    id: int
    name: str
    slug: str
    delegation_name: Optional[str]
    department: str
    municipality: str
    address: str
    description: str
    announcements: str
    maps_embed_url: Optional[str]
    youtube_channel_url: Optional[str]
    pastor_name: str
    pastor_photo_url: Optional[str]
    pastor_bio: str
    pastor_years_ministry: int
    pastor_contact: str
    pastor_delegations: str
    schedules: List[ScheduleOut] = Field(default_factory=list)
    sermons: List[SermonOut] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)