from __future__ import annotations

import time

from django.db import OperationalError, transaction
from django.db.models import F
from rest_framework.exceptions import NotFound, ValidationError

from apps.articles.services.reaction_service import ReactionActor
from apps.ugc.models import UGCBookmark, UGCReaction, UGCUserProfile, UserNewsSubmission


class UGCReactionService:
    @staticmethod
    def get_public_submission(submission_id: str, *, lock: bool = False) -> UserNewsSubmission:
        blocked_user_ids = UGCUserProfile.objects.filter(
            is_blocked_uploader=True,
        ).values('user_id')
        queryset = UserNewsSubmission.objects.exclude(user_id__in=blocked_user_ids)
        if lock:
            queryset = queryset.select_for_update()
        try:
            return queryset.get(
                id=submission_id,
                status=UserNewsSubmission.Status.APPROVED,
            )
        except UserNewsSubmission.DoesNotExist:
            raise NotFound('Submission not found.')

    @classmethod
    def set_reaction(cls, *, submission_id: str, actor: ReactionActor, reaction_type: str) -> dict:
        if reaction_type not in UGCReaction.ReactionType.values:
            raise ValidationError({'reaction_type': 'reaction_type must be like or dislike.'})
        return cls._with_database_retry(
            lambda: cls._set_reaction_once(
                submission_id=submission_id,
                actor=actor,
                reaction_type=reaction_type,
            )
        )

    @classmethod
    def _set_reaction_once(cls, *, submission_id: str, actor: ReactionActor, reaction_type: str) -> dict:
        with transaction.atomic():
            submission = cls.get_public_submission(submission_id, lock=True)
            reaction = cls._locked_reaction(submission=submission, actor=actor)
            previous = reaction.reaction_type if reaction else None
            if reaction is None:
                UGCReaction.objects.create(
                    submission=submission,
                    user=actor.user,
                    guest_actor_hash=actor.guest_actor_hash,
                    reaction_type=reaction_type,
                )
                cls._increment(submission.id, reaction_type, 1)
            elif previous != reaction_type:
                reaction.reaction_type = reaction_type
                reaction.save(update_fields=['reaction_type', 'updated_at'])
                cls._increment(submission.id, previous, -1)
                cls._increment(submission.id, reaction_type, 1)
            submission.refresh_from_db(fields=['like_count', 'dislike_count'])
            return cls._payload(submission=submission, reaction_type=reaction_type)

    @classmethod
    def remove_reaction(cls, *, submission_id: str, actor: ReactionActor) -> dict:
        return cls._with_database_retry(
            lambda: cls._remove_reaction_once(submission_id=submission_id, actor=actor)
        )

    @classmethod
    def _remove_reaction_once(cls, *, submission_id: str, actor: ReactionActor) -> dict:
        with transaction.atomic():
            submission = cls.get_public_submission(submission_id, lock=True)
            reaction = cls._locked_reaction(submission=submission, actor=actor)
            previous = reaction.reaction_type if reaction else None
            if reaction:
                reaction.delete()
                cls._increment(submission.id, previous, -1)
            submission.refresh_from_db(fields=['like_count', 'dislike_count'])
            return cls._payload(submission=submission, reaction_type=None)

    @staticmethod
    def _locked_reaction(*, submission: UserNewsSubmission, actor: ReactionActor) -> UGCReaction | None:
        queryset = UGCReaction.objects.select_for_update().filter(submission=submission)
        if actor.user:
            queryset = queryset.filter(user=actor.user)
        else:
            queryset = queryset.filter(guest_actor_hash=actor.guest_actor_hash)
        return queryset.first()

    @staticmethod
    def _increment(submission_id, reaction_type: str | None, delta: int) -> None:
        if reaction_type == UGCReaction.ReactionType.LIKE:
            field = 'like_count'
        elif reaction_type == UGCReaction.ReactionType.DISLIKE:
            field = 'dislike_count'
        else:
            return
        queryset = UserNewsSubmission.objects.filter(id=submission_id)
        if delta < 0:
            queryset = queryset.filter(**{f'{field}__gt': 0})
        queryset.update(**{field: F(field) + delta})

    @staticmethod
    def _payload(*, submission: UserNewsSubmission, reaction_type: str | None) -> dict:
        return {
            'submission_id': str(submission.id),
            'reaction_type': reaction_type,
            'my_reaction': reaction_type,
            'like_count': int(submission.like_count or 0),
            'dislike_count': int(submission.dislike_count or 0),
        }

    @staticmethod
    def _with_database_retry(operation, *, attempts: int = 8) -> dict:
        last_error = None
        for attempt in range(max(1, attempts)):
            try:
                return operation()
            except OperationalError as exc:
                last_error = exc
                message = str(exc).lower()
                retryable = any(token in message for token in ('locked', 'deadlock', 'could not serialize'))
                if not retryable or attempt >= attempts - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))
        raise last_error


class UGCBookmarkService:
    @staticmethod
    @transaction.atomic
    def toggle(*, submission_id: str, user) -> tuple[dict, bool]:
        submission = UGCReactionService.get_public_submission(submission_id, lock=True)
        bookmark = UGCBookmark.objects.select_for_update().filter(
            submission=submission,
            user=user,
        ).first()
        if bookmark:
            bookmark.delete()
            return {'bookmarked': False}, False
        UGCBookmark.objects.create(submission=submission, user=user)
        return {'bookmarked': True}, True


def attach_ugc_engagement(items, *, actor: ReactionActor | None = None, user=None) -> None:
    submissions = list(items or [])
    for submission in submissions:
        submission.my_reaction = getattr(submission, 'my_reaction', None)
        submission.is_bookmarked = bool(getattr(submission, 'is_bookmarked', False))
    if not submissions:
        return

    submission_ids = [submission.id for submission in submissions]
    if actor:
        reactions = UGCReaction.objects.filter(submission_id__in=submission_ids)
        if actor.user:
            reactions = reactions.filter(user=actor.user)
        else:
            reactions = reactions.filter(guest_actor_hash=actor.guest_actor_hash)
        reaction_map = {
            reaction.submission_id: reaction.reaction_type
            for reaction in reactions.only('submission_id', 'reaction_type')
        }
        for submission in submissions:
            submission.my_reaction = reaction_map.get(submission.id)

    if user and getattr(user, 'is_authenticated', False):
        bookmarked_ids = set(
            UGCBookmark.objects.filter(user=user, submission_id__in=submission_ids)
            .values_list('submission_id', flat=True)
        )
        for submission in submissions:
            submission.is_bookmarked = submission.id in bookmarked_ids
