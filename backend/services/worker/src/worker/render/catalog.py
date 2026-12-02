"""Authoritative public catalog; legacy render profiles stay supported internally."""

import json
from pathlib import Path

from worker.render.creative_registry import registry

TEMPLATES = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))

TEMPLATES.extend(
    {"id": t.id, "name": t.name, "use": t.description, "badge": t.category}
    for t in registry().templates
)
TEMPLATE_IDS = frozenset(item["id"] for item in TEMPLATES)
LEGACY_IDS = frozenset(
    {
        "cinematic",
        "animation",
        "vintage",
        "short-countdown",
        "reels-aurora",
        "reels-editorial",
        "reels-neon",
        "reels-comparison",
    }
)
SUPPORTED_IDS = TEMPLATE_IDS | LEGACY_IDS
