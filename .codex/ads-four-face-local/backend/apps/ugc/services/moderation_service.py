from django.db import transaction

from django.conf import settings
from django.utils import timezone

from apps.ugc.models import ModerationLog, UGCUserProfile, UserNewsSubmission
from apps.ugc.validators.workflow_validator import WorkflowTransitionError, validate_transition
from apps.core.utils.logging import structured_log


class ModerationService:
    @staticmethod
    def submit_for_review(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        return ModerationService._transition(
            submission,
            UserNewsSubmission.Status.PENDING_REVIEW,
            ModerationLog.Action.SUBMIT_FOR_REVIEW,
            admin_user,
            notes,
        )

    @staticmethod
    @transaction.atomic
    def approve(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        submission = ModerationService._ensure_reviewable(submission, admin_user=admin_user)
        if ModerationService._requires_branded_media(submission):
            raise WorkflowTransitionError('Branded media is required before approval.')
        updated = ModerationService._transition(
            submission,
            UserNewsSubmission.Status.APPROVED,
            ModerationLog.Action.APPROVE,
            admin_user,
            notes,
            publish=True,
        )
        from apps.rewards.services import RewardService

        RewardService.award_ugc_approval_reward(updated, approved_by=admin_user)
        return updated

    @staticmethod
    def reject(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        submission = ModerationService._ensure_reviewable(submission, admin_user=admin_user)
        return ModerationService._transition(
            submission,
            UserNewsSubmission.Status.REJECTED,
            ModerationLog.Action.REJECT,
            admin_user,
            notes,
        )

    @staticmethod
    def flag(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        submission = ModerationService._ensure_reviewable(submission, admin_user=admin_user)
        return ModerationService._transition(
            submission,
            UserNewsSubmission.Status.FLAGGED,
            ModerationLog.Action.FLAG,
            admin_user,
            notes,
        )

    @staticmethod
    def reopen(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        return ModerationService._transition(
            submission,
            UserNewsSubmission.Status.UNDER_REVIEW,
            ModerationLog.Action.REOPEN,
            admin_user,
            notes,
        )

    @staticmethod
    def unpublish(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        updated = ModerationService._transition(
            submission,
            UserNewsSubmission.Status.UNPUBLISHED,
            ModerationLog.Action.UNPUBLISH,
            admin_user,
            notes,
        )
        from apps.notifications.models import Notification

        Notification.objects.filter(
            content_type='ugc',
            content_id=submission.pk,
            status__in=[Notification.StatusChoice.PENDING, Notification.StatusChoice.PROCESSING],
        ).update(status=Notification.StatusChoice.CANCELLED)
        return updated

    @staticmethod
    def republish(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UserNewsSubmission:
        return ModerationService._transition(
            submission,
            UserNewsSubmission.Status.APPROVED,
            ModerationLog.Action.REPUBLISH,
            admin_user,
            notes,
            publish=True,
        )

    @staticmethod
    def block_uploader(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UGCUserProfile:
        profile = ModerationService._profile_for(submission)
        profile.is_blocked_uploader = True
        profile.save(update_fields=['is_blocked_uploader', 'updated_at'])
        ModerationService._log_profile_action(submission, ModerationLog.Action.BLOCK_UPLOADER, admin_user, notes)
        return profile

    @staticmethod
    def unblock_uploader(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UGCUserProfile:
        profile = ModerationService._profile_for(submission)
        profile.is_blocked_uploader = False
        profile.save(update_fields=['is_blocked_uploader', 'updated_at'])
        ModerationService._log_profile_action(submission, ModerationLog.Action.UNBLOCK_UPLOADER, admin_user, notes)
        return profile

    @staticmethod
    def increase_trust(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UGCUserProfile:
        profile = ModerationService._profile_for(submission)
        profile.trust_score += int(getattr(settings, 'UGC_TRUST_STEP', 10))
        if profile.trust_score >= int(getattr(settings, 'UGC_TRUSTED_SCORE_THRESHOLD', 50)):
            profile.reporter_level = UGCUserProfile.ReporterLevel.TRUSTED_REPORTER
        profile.save(update_fields=['trust_score', 'reporter_level', 'updated_at'])
        ModerationService._log_profile_action(submission, ModerationLog.Action.INCREASE_TRUST, admin_user, notes)
        return profile

    @staticmethod
    def decrease_trust(submission: UserNewsSubmission, admin_user=None, notes: str = '') -> UGCUserProfile:
        profile = ModerationService._profile_for(submission)
        profile.trust_score = max(0, profile.trust_score - int(getattr(settings, 'UGC_TRUST_STEP', 10)))
        if profile.trust_score < int(getattr(settings, 'UGC_TRUSTED_SCORE_THRESHOLD', 50)):
            profile.reporter_level = UGCUserProfile.ReporterLevel.VERIFIED_USER if profile.mobile_verified_at else UGCUserProfile.ReporterLevel.NEW_USER
        profile.save(update_fields=['trust_score', 'reporter_level', 'updated_at'])
        ModerationService._log_profile_action(submission, ModerationLog.Action.DECREASE_TRUST, admin_user, notes)
        return profile

    @staticmethod
    @transaction.atomic
    def _transition(
        submission,
        new_status: str,
        action: str,
        admin_user=None,
        notes: str = '',
        publish: bool = False,
    ):
        old_status = submission.status
        validate_transition(old_status, new_status)
        submission.status = new_status
        update_fields = ['status', 'admin_notes', 'updated_at']
        if publish:
            submission.published_at = timezone.now()
            update_fields.append('published_at')
        if notes:
            submission.admin_notes = notes
        submission.save(update_fields=update_fields)
        moderation_log = ModerationLog.objects.create(
            submission=submission,
            admin_user=admin_user if getattr(admin_user, 'is_authenticated', True) else None,
            action=action,
            old_status=old_status,
            new_status=new_status,
            notes=notes,
        )
        structured_log(
            'info',
            'ugc_moderation_transition',
            submission_id=str(submission.id),
            action=action,
            old_status=old_status,
            new_status=new_status,
            admin_user_id=str(getattr(admin_user, 'id', '') or ''),
        )
        from apps.notifications.services import UGCReporterNotificationService
        transaction.on_commit(
            lambda: UGCReporterNotificationService.notify(
                submission,
                transition_id=moderation_log.pk,
                status=new_status,
            )
        )
        return submission

    @staticmethod
    def _ensure_reviewable(submission: UserNewsSubmission, admin_user=None) -> UserNewsSubmission:
        if submission.status == UserNewsSubmission.Status.PENDING:
            return ModerationService.submit_for_review(
                submission,
                admin_user=admin_user,
                notes='Auto-submitted for review before moderation action.',
            )
        return submission

    @staticmethod
    def _profile_for(submission: UserNewsSubmission) -> UGCUserProfile:
        profile, _created = UGCUserProfile.objects.get_or_create(user=submission.user)
        return profile

    @staticmethod
    def _requires_branded_media(submission: UserNewsSubmission) -> bool:
        if not bool(getattr(settings, 'UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL', False)):
            return False
        has_media = bool(
            submission.media_url
            or submission.original_media_url
            or submission.media_type
            or submission.content_type in {
                UserNewsSubmission.ContentType.IMAGE,
                UserNewsSubmission.ContentType.VIDEO,
            }
        )
        return has_media and not bool(submission.branded_media_url)

    @staticmethod
    def _log_profile_action(submission, action: str, admin_user=None, notes: str = ''):
        ModerationLog.objects.create(
            submission=submission,
            admin_user=admin_user if getattr(admin_user, 'is_authenticated', True) else None,
            action=action,
            old_status=submission.status,
            new_status=submission.status,
            notes=notes,
        )
        structured_log(
            'info',
            'ugc_moderation_profile_action',
            submission_id=str(submission.id),
            action=action,
            status=submission.status,
            admin_user_id=str(getattr(admin_user, 'id', '') or ''),
        )
