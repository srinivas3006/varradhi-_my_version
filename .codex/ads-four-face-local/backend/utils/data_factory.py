from __future__ import annotations

from faker import Faker


fake = Faker()


def profile_update_payload() -> dict[str, str | int]:
    return {
        "full_name": fake.name(),
        "preferred_language": "en",
        "theme": "system",
        "font_size": fake.random_int(min=12, max=24),
    }
