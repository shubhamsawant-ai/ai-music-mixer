"""Helper functions used by studio.services.track_creation_service."""

from __future__ import annotations

from typing import List

from studio.models.session import ArrangementSection


def language_native_fallback_lyrics(
    *,
    title: str,
    concept: str,
    lang_code: str,
    lang_label: str,
    style_label: str,
    sections: List[ArrangementSection],
) -> str:
    clean_c = (concept or title or "").strip().lower()
    if lang_code == "sa":
        if any(k in clean_c for k in ("shiva", "rudra", "tandav", "mahakal", "shambho")):
            verse_lines = [
                "Om Namah Shivaya Shambho Shankara",
                "Jatajuta Samyukta Ardha Nari Ishwara",
                "Damru Nadena Garjate Ghora Tandavam",
                "Kala Bhairava Rupa Raksha Mam Sadashiva",
            ]
            hook_lines = [
                "Har Har Mahadev Shambho Shivaya",
                "Rudra Tandava Nadena Prachanda Shaktih",
            ]
        elif any(k in clean_c for k in ("durga", "kali", "shakti", "devi", "mata")):
            verse_lines = [
                "Om Aim Hreem Kleem Chamundayai Vichche",
                "Sarva Mangala Mangalye Shive Sarvartha Sadhike",
                "Sharanye Tryambake Gauri Narayani Namostute",
                "Shakti Rupa Mahadevi Deva Rakshini Sada",
            ]
            hook_lines = [
                "Jai Mata Di Shakti Rupa Jagadamba",
                "Om Kleem Kalikayai Namah Prachanda Tejah",
            ]
        else:
            verse_lines = [
                "Om Bhur Bhuvah Swah Tat Savitur Varenyam",
                "Bhargo Devasya Dhimahi Dhiyo Yo Nah Prachodayat",
                "Asato Ma Sadgamaya Tamaso Ma Jyotirgamaya",
                "Om Shanti Shanti Shantih Sarva Bhuta Hite Ratah",
            ]
            hook_lines = [
                "Om Namah Shivaya Satyam Shivam Sundaram",
                "Purna Madah Purnam Idam Purnat Purnam Udachyate",
            ]
        breakdown_lines = ["Om Shanti Om Shanti", "Tat Tvam Asi Brahma Satyam"]
    else:
        topic = " ".join(clean_c.split()[:8]) or title
        verse_lines = [
            f"[{lang_label}] {topic} — deep pulse rising through the night",
            f"[{lang_label}] Every beat locks in with steady breath and fire",
            f"[{lang_label}] Clear rhythm driving forward bar after bar",
            f"[{lang_label}] Unbroken energy carrying the groove to the peak",
        ]
        hook_lines = [
            f"[{lang_label}] {title} — {lang_label} hook rising on the drop",
            f"[{lang_label}] Full motion forward, locked into the beat",
        ]
        breakdown_lines = [
            f"[{lang_label}] Calm mid-break breathing space",
            f"[{lang_label}] Returning to the main {lang_label} chorus",
        ]

    blocks: List[str] = []
    for sec in sections:
        sid = sec.id.lower()
        if "intro" in sid:
            blocks.append(f"[{sec.name}]\n[Instrumental] ({sec.mood_note})")
        elif "verse" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(verse_lines))
        elif "drop_1" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(hook_lines))
        elif "breakdown" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(breakdown_lines))
        elif "drop_2" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(hook_lines))
        else:
            blocks.append(f"[{sec.name}]\n[Instrumental] ({style_label} release)")
    return "\n\n".join(blocks)
