"""
Account deletion request workflow (Play Store / GDPR "delete my account").

Why the account is anonymised rather than row-deleted:
- RewardTransaction.wallet is PROTECT while RewardWallet.user is CASCADE, so a
  plain User.delete() raises ProtectedError for anyone who ever earned a reward.
- UserNewsSubmission and ArticleComment CASCADE from the user, so a row delete
  would silently pull published content back out of the live feed.

So personal and behavioural data is purged outright, while published content and
the financial ledger are retained with the identity stripped off them.
"""
from __future__ import annotations

import logging
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import AccountDeletionRequest

User = get_user_model()
logger = logging.getLogger(__name__)

ANONYMISED_EMAIL_DOMAIN = 'deleted.invalid'


def mask_email(email: str) -> str:
    """j***@gmail.com — enough to reconcile an audit trail, not enough to identify."""
    email = str(email or '').strip()
    if '@' not in email:
        return ''
    local, _, domain = email.partition('@')
    keep = local[:2]
    return f'{keep}{"*" * max(len(local) - len(keep), 1)}@{domain}'


class AccountDeletionService:

    # ── User-facing ───────────────────────────────────────────────────────────

    @staticmethod
    def get_active_request(user) -> AccountDeletionRequest | None:
        return (
            AccountDeletionRequest.objects
            .filter(user=user, status=AccountDeletionRequest.Status.PENDING)
            .first()
        )

    @staticmethod
    def get_latest_request(user) -> AccountDeletionRequest | None:
        return AccountDeletionRequest.objects.filter(user=user).order_by('-created_at', '-id').first()

    @classmethod
    def create_request(cls, *, user, reason: str, notes: str = '', ip_address: str | None = None) -> AccountDeletionRequest:
        if getattr(user, 'is_admin', False) or getattr(user, 'is_staff', False):
            raise ValidationError({
                'detail': 'Staff accounts cannot be deleted through this flow. Contact another administrator.'
            })
        if reason not in AccountDeletionRequest.Reason.values:
            raise ValidationError({'reason': 'Invalid reason.'})

        with transaction.atomic():
            existing = (
                AccountDeletionRequest.objects
                .select_for_update()
                .filter(user=user, status=AccountDeletionRequest.Status.PENDING)
                .first()
            )
            if existing:
                raise ValidationError({
                    'detail': 'A deletion request is already pending review.',
                    'request_id': str(existing.id),
                })

            deletion_request = AccountDeletionRequest.objects.create(
                user=user,
                user_identifier=str(user.id),
                user_email=user.email,
                user_full_name=user.full_name or '',
                reason=reason,
                notes=notes or '',
                requested_ip=ip_address or None,
            )

        logger.info('account_deletion_requested user=%s request=%s', user.id, deletion_request.id)
        return deletion_request

    @classmethod
    def cancel_request(cls, *, user) -> AccountDeletionRequest:
        with transaction.atomic():
            deletion_request = (
                AccountDeletionRequest.objects
                .select_for_update()
                .filter(user=user, status=AccountDeletionRequest.Status.PENDING)
                .first()
            )
            if not deletion_request:
                raise ValidationError({'detail': 'No pending deletion request to cancel.'})
            deletion_request.status = AccountDeletionRequest.Status.CANCELLED
            deletion_request.save(update_fields=['status', 'updated_at'])

        logger.info('account_deletion_cancelled user=%s request=%s', user.id, deletion_request.id)
        return deletion_request

    # ── Admin review ──────────────────────────────────────────────────────────

    @classmethod
    def reject(cls, *, deletion_request: AccountDeletionRequest, admin_user, admin_notes: str = '') -> AccountDeletionRequest:
        if deletion_request.status != AccountDeletionRequest.Status.PENDING:
            raise ValidationError({'detail': f'Only pending requests can be rejected (current: {deletion_request.status}).'})

        deletion_request.status = AccountDeletionRequest.Status.REJECTED
        deletion_request.reviewed_by = admin_user
        deletion_request.reviewed_at = timezone.now()
        deletion_request.admin_notes = admin_notes or ''
        deletion_request.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'admin_notes', 'updated_at'])

        logger.info('account_deletion_rejected request=%s admin=%s', deletion_request.id, admin_user.id)
        return deletion_request

    @classmethod
    def approve_and_delete(cls, *, deletion_request: AccountDeletionRequest, admin_user, admin_notes: str = '') -> AccountDeletionRequest:
        if deletion_request.status != AccountDeletionRequest.Status.PENDING:
            raise ValidationError({'detail': f'Only pending requests can be approved (current: {deletion_request.status}).'})

        user = deletion_request.user
        if user is None:
            raise ValidationError({'detail': 'The account attached to this request no longer exists.'})
        if user.id == admin_user.id:
            raise ValidationError({'detail': 'Admins cannot delete their own account through this flow.'})
        if user.is_admin or user.is_staff:
            raise ValidationError({'detail': 'Remove admin/staff access before deleting this account.'})

        with transaction.atomic():
            summary = cls.purge_user_data(user)
            cls.anonymise_user(user)

            deletion_request.status = AccountDeletionRequest.Status.APPROVED
            deletion_request.reviewed_by = admin_user
            deletion_request.reviewed_at = timezone.now()
            deletion_request.executed_at = timezone.now()
            deletion_request.admin_notes = admin_notes or ''
            deletion_request.purge_summary = summary
            deletion_request.user_email = mask_email(deletion_request.user_email)
            deletion_request.user_full_name = ''
            deletion_request.requested_ip = None
            deletion_request.save()

        logger.info(
            'account_deletion_executed request=%s admin=%s purged=%s',
            deletion_request.id, admin_user.id, summary,
        )
        return deletion_request

    # ── Deletion mechanics ────────────────────────────────────────────────────

    @staticmethod
    def purge_user_data(user) -> dict:
        """Hard-delete personal/behavioural data; detach identity from retained records."""
        from apps.analytics.models import AnalyticsEvent, UserInterestProfile, UserPreference
        from apps.articles.models import ArticleReaction, ReadingHistory
        from apps.bookmarks.models import Bookmark
        from apps.notifications.models import (
            GuestDeviceSession,
            NotificationPreference,
            NotificationSubscription,
            UserNotification,
        )
        from apps.polls.models import UserVote
        from apps.rewards.models import RewardPayoutRequest
        from apps.search.models import SearchLog
        from apps.ugc.models import UGCBookmark, UGCReaction, UGCUserProfile, UserNewsSubmission, UserOTP

        summary: dict[str, int] = {}

        def purge(label: str, queryset) -> None:
            deleted, _ = queryset.delete()
            summary[label] = deleted

        # OTP records are keyed by mobile number, not by user — collect before the
        # profile holding that number is removed.
        mobiles = set(
            UGCUserProfile.objects.filter(user=user)
            .exclude(verified_mobile='')
            .values_list('verified_mobile', flat=True)
        )
        mobiles.update(
            UserNewsSubmission.objects.filter(user=user)
            .exclude(mobile='')
            .values_list('mobile', flat=True)
        )

        # Removed outright — device, behavioural and preference data.
        purge('device_sessions', user.device_sessions.all())
        purge('password_reset_tokens', user.password_reset_tokens.all())
        purge('followed_locations', user.followed_locations.all())
        purge('recent_locations', user.recent_locations.all())
        purge('bookmarks', Bookmark.objects.filter(user=user))
        purge('reading_history', ReadingHistory.objects.filter(user=user))
        purge('article_reactions', ArticleReaction.objects.filter(user=user))
        purge('ugc_reactions', UGCReaction.objects.filter(user=user))
        purge('ugc_bookmarks', UGCBookmark.objects.filter(user=user))
        purge('poll_votes', UserVote.objects.filter(user=user))
        purge('notification_preference', NotificationPreference.objects.filter(user=user))
        purge('notification_subscriptions', NotificationSubscription.objects.filter(user=user))
        purge('user_notifications', UserNotification.objects.filter(user=user))
        purge('analytics_preference', UserPreference.objects.filter(user=user))
        purge('interest_profile', UserInterestProfile.objects.filter(user=user))
        purge('ugc_profile', UGCUserProfile.objects.filter(user=user))
        if mobiles:
            purge('otp_records', UserOTP.objects.filter(mobile__in=mobiles))

        # Retained, identity detached.
        summary['search_logs_anonymised'] = SearchLog.objects.filter(user=user).update(user=None)
        summary['analytics_events_anonymised'] = AnalyticsEvent.objects.filter(user=user).update(user=None)
        purge('push_installations', GuestDeviceSession.objects.filter(owner=user))
        summary['ugc_submissions_scrubbed'] = UserNewsSubmission.objects.filter(user=user).update(mobile='')
        summary['reward_payouts_scrubbed'] = RewardPayoutRequest.objects.filter(user=user).update(
            payout_mobile='', payout_upi_id='', payout_account_name='',
        )
        return summary

    @staticmethod
    def anonymise_user(user) -> None:
        """Strip the account of identity and make it permanently unusable."""
        if user.profile_image:
            try:
                user.profile_image.delete(save=False)
            except Exception:  # storage backend may already be missing the file
                logger.warning('profile_image_delete_failed user=%s', user.id, exc_info=True)

        user.email = f'deleted-user-{uuid.uuid4().hex[:12]}@{ANONYMISED_EMAIL_DOMAIN}'
        user.full_name = ''
        user.profile_image = None
        user.is_active = False
        user.is_staff = False
        user.is_admin = False
        user.is_contributor = False
        user.set_unusable_password()

        for field in (
            'location_lat', 'location_lon', 'location_city', 'location_state',
            'location_country', 'location_district', 'location_village',
            'location_subdistrict', 'location_source', 'location_updated_at',
            'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
        ):
            setattr(user, field, None)

        user.save()
