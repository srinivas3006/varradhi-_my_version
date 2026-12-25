from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.core import signing
from django.db.models import Q
from rest_framework.exceptions import ValidationError


TYPE_RANK = {'article': 1, 'ugc': 0}
CURSOR_SALT = 'bookmarks.combined.cursor.v1'


@dataclass(frozen=True)
class BookmarkCursor:
    created_at: datetime
    feed_item_type: str
    bookmark_id: UUID
    reverse: bool = False

    @property
    def key(self):
        return (
            self.created_at,
            TYPE_RANK[self.feed_item_type],
            str(self.bookmark_id),
        )


def decode_cursor(value: str | None) -> BookmarkCursor | None:
    if not value:
        return None
    try:
        payload = signing.loads(value, salt=CURSOR_SALT)
        feed_item_type = payload['type']
        if feed_item_type not in TYPE_RANK:
            raise ValueError
        created_at = datetime.fromisoformat(payload['created_at'])
        if created_at.tzinfo is None:
            raise ValueError
        return BookmarkCursor(
            created_at=created_at,
            feed_item_type=feed_item_type,
            bookmark_id=UUID(payload['id']),
            reverse=bool(payload.get('reverse', False)),
        )
    except (KeyError, TypeError, ValueError, signing.BadSignature):
        raise ValidationError({'cursor': 'Invalid cursor.'})


def encode_cursor(item: dict, *, reverse: bool = False) -> str:
    return signing.dumps(
        {
            'created_at': item['created_at'].isoformat(),
            'type': item['feed_item_type'],
            'id': str(item['id']),
            'reverse': reverse,
        },
        salt=CURSOR_SALT,
        compress=True,
    )


def key_filter(feed_item_type: str, cursor: BookmarkCursor, *, after: bool) -> Q:
    """Filter one bookmark table relative to a cursor in global sort order."""

    rank = TYPE_RANK[feed_item_type]
    cursor_rank = TYPE_RANK[cursor.feed_item_type]
    date_lookup = 'created_at__gt' if after else 'created_at__lt'
    id_lookup = 'id__gt' if after else 'id__lt'
    query = Q(**{date_lookup: cursor.created_at})

    include_same_timestamp = rank > cursor_rank if after else rank < cursor_rank
    if include_same_timestamp:
        query |= Q(created_at=cursor.created_at)
    elif rank == cursor_rank:
        query |= Q(created_at=cursor.created_at, **{id_lookup: cursor.bookmark_id})
    return query


def item_key(item: dict):
    return (
        item['created_at'],
        TYPE_RANK[item['feed_item_type']],
        str(item['id']),
    )
