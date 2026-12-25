"""Poll business logic."""
import hashlib
import logging

from django.db import IntegrityError, transaction
from django.db.models import F
from rest_framework.exceptions import ValidationError

from apps.core.exceptions import ServiceException
from apps.core.client_ip import get_client_ip

from .models import Poll, PollOption, UserVote

logger = logging.getLogger(__name__)


class PollService:
    @staticmethod
    def voter_key_for_request(request) -> str:
        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            return f'user:{user.id}'
        device_id = (request.headers.get('X-Device-ID') or '').strip()
        if device_id:
            return f'device:{device_id[:100]}'
        ip = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')
        digest = hashlib.sha256(f'{ip}|{user_agent}'.encode('utf-8')).hexdigest()
        return f'anon:{digest}'

    @staticmethod
    def submit_vote(*, user, poll_id: str, voter_key: str, choice: str = '', option_id=None,
                    audience_location=(None, None)) -> Poll:
        if not choice and not option_id:
            raise ValidationError({'option_id': 'Provide option_id or legacy choice.'})

        with transaction.atomic():
            try:
                poll = Poll.objects.select_for_update().prefetch_related('options').get(id=poll_id, is_active=True)
            except Poll.DoesNotExist:
                raise ServiceException('Poll not found or is no longer active.', code='poll_not_found')

            if poll.is_expired:
                raise ServiceException('This poll has expired.', code='poll_expired')
            from .targeting import audience_q
            from rest_framework.exceptions import PermissionDenied
            if not Poll.objects.filter(pk=poll.pk).filter(audience_q(audience_location)).exists():
                raise PermissionDenied('This poll is not available for your saved location.')

            options_exist = poll.options.exists()
            selected_option = None
            selected_choice = str(choice or '')

            if option_id:
                try:
                    selected_option = PollOption.objects.get(id=option_id, poll=poll)
                except PollOption.DoesNotExist:
                    raise ValidationError({'option_id': 'Invalid poll option.'})
                selected_choice = str(selected_option.id)
            elif options_exist:
                legacy_index = {'a': 0, 'b': 1}.get(selected_choice)
                options = list(poll.options.all())
                if legacy_index is None or legacy_index >= len(options):
                    raise ValidationError({'choice': 'Invalid choice for this poll.'})
                selected_option = options[legacy_index]
                selected_choice = str(selected_option.id)
            elif selected_choice not in ('a', 'b'):
                raise ValidationError({'choice': 'Choice must be "a" or "b".'})

            voter_filter = {'poll': poll}
            if user and user.is_authenticated:
                voter_filter['user'] = user
            else:
                voter_filter['voter_key'] = voter_key

            if UserVote.objects.filter(**voter_filter).exists():
                raise ServiceException('You have already voted on this poll.', code='already_voted')

            try:
                UserVote.objects.create(
                    poll=poll,
                    user=user if user and user.is_authenticated else None,
                    option=selected_option,
                    choice=selected_choice,
                    voter_key=voter_key,
                )
            except IntegrityError:
                raise ServiceException('You have already voted on this poll.', code='already_voted')

            if selected_option:
                PollOption.objects.filter(id=selected_option.id).update(vote_count=F('vote_count') + 1)
                if selected_option.sort_order == 0:
                    Poll.objects.filter(id=poll_id).update(vote_a_count=F('vote_a_count') + 1)
                elif selected_option.sort_order == 1:
                    Poll.objects.filter(id=poll_id).update(vote_b_count=F('vote_b_count') + 1)
            elif selected_choice == 'a':
                Poll.objects.filter(id=poll_id).update(vote_a_count=F('vote_a_count') + 1)
            else:
                Poll.objects.filter(id=poll_id).update(vote_b_count=F('vote_b_count') + 1)

        poll.refresh_from_db()
        logger.info('Vote cast: voter=%s poll=%s choice=%s', voter_key, poll_id, selected_choice)
        return poll

    @staticmethod
    @transaction.atomic
    def manage(poll_id, action):
        from django.utils import timezone
        from rest_framework.exceptions import NotFound
        try:
            poll = Poll.objects.select_for_update().get(pk=poll_id)
        except Poll.DoesNotExist:
            raise NotFound('Poll not found.')
        if action == 'reset':
            UserVote.objects.filter(poll=poll).delete()
            PollOption.objects.filter(poll=poll).update(vote_count=0)
            poll.vote_a_count = poll.vote_b_count = 0
            poll.save(update_fields=['vote_a_count', 'vote_b_count', 'updated_at'])
        else:
            poll.is_active = action == 'reopen'
            if action == 'reopen' and poll.ends_at and poll.ends_at <= timezone.now():
                poll.ends_at = None
            poll.save(update_fields=['is_active', 'ends_at', 'updated_at'])
        return poll
