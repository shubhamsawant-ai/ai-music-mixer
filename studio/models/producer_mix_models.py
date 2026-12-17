"""Data models used by studio.pipeline.producer_mix."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProducerMixPlan(BaseModel):
    source: str = "studio-fallback"
    reasoning: str = "Warm, stress-relieving studio balance with tight kick-bass glue, vocal breathing, and shared room space."

    vocal_target_lufs: float = Field(default=-16.0, ge=-22.0, le=-12.0)
    drums_target_lufs: float = Field(default=-19.5, ge=-28.0, le=-14.0)
    bass_target_lufs: float = Field(default=-20.0, ge=-28.0, le=-14.0)
    chords_target_lufs: float = Field(default=-22.5, ge=-30.0, le=-16.0)

    vocal_highpass_hz: float = Field(default=95.0, ge=70.0, le=150.0)
    vocal_mud_cut_db: float = Field(default=-2.2, ge=-5.0, le=0.0)
    vocal_presence_3k_db: float = Field(default=1.4, ge=-1.0, le=3.5)
    vocal_air_10k_db: float = Field(default=1.2, ge=-1.0, le=3.5)

    drum_punch_60hz_db: float = Field(default=2.2, ge=-1.0, le=5.5)
    drum_crisp_7k_db: float = Field(default=1.8, ge=-2.0, le=4.5)
    bass_warmth_75hz_db: float = Field(default=2.4, ge=-2.0, le=6.0)
    chords_lowpass_hz: float = Field(default=11500.0, ge=6000.0, le=17000.0)

    kick_to_bass_duck_db: float = Field(default=2.8, ge=0.0, le=6.0)
    vocal_pocket_duck_db: float = Field(default=3.2, ge=0.0, le=6.0)
    hold_drum_soften_db: float = Field(default=2.8, ge=0.0, le=6.0)
    gap_chords_lift_db: float = Field(default=1.8, ge=0.0, le=4.0)

    room_size: float = Field(default=0.38, ge=0.15, le=0.65)
    room_damping: float = Field(default=0.72, ge=0.40, le=0.95)
    room_vocal_send: float = Field(default=0.14, ge=0.0, le=0.30)
    room_chords_send: float = Field(default=0.11, ge=0.0, le=0.28)
    room_drums_send: float = Field(default=0.06, ge=0.0, le=0.20)

    master_target_lufs: float = Field(default=-14.0, ge=-18.0, le=-6.5)
