import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from difflib import SequenceMatcher

from django.conf import settings
from django.utils import timezone

from apps.ugc.models import UserNewsSubmission


@dataclass(frozen=True)
class DuplicateResult:
    duplicate_score: Decimal
    duplicate_matches: list[dict]
    review_required: bool


class DuplicateService:
    EXACT_TITLE_MIN_LENGTH = 15
    EXACT_DESCRIPTION_MIN_LENGTH = 50

    @staticmethod
    def detect(
        data: dict,
        *,
        exclude_submission_id=None,
        reference_time=None,
        include_future=False,
    ) -> DuplicateResult:
        window_hours = int(getattr(settings, 'UGC_DUPLICATE_WINDOW_HOURS', 168))
        candidate_limit = int(getattr(settings, 'UGC_DUPLICATE_CANDIDATE_LIMIT', 500))
        threshold = Decimal(str(getattr(settings, 'UGC_DUPLICATE_REVIEW_THRESHOLD', '0.75')))
        reference_time = reference_time or timezone.now()
        since = reference_time - timedelta(hours=window_hours)
        until = reference_time + timedelta(hours=window_hours) if include_future else reference_time
        qs = UserNewsSubmission.objects.filter(
            created_at__gte=since,
            created_at__lte=until,
        )
        if exclude_submission_id:
            qs = qs.exclude(id=exclude_submission_id)

        best = Decimal('0')
        matches = []
        for submission in qs.order_by('-created_at')[:candidate_limit]:
            score, signals = DuplicateService._score(data, submission)
            if score > 0:
                match = {
                    'id': str(submission.id),
                    'title': submission.title,
                    'score': float(score),
                    'reason': signals['reason'],
                    'signals': signals,
                }
                matches.append(match)
            if score > best:
                best = score

        matches = sorted(matches, key=lambda item: item['score'], reverse=True)[:5]
        return DuplicateResult(
            duplicate_score=best.quantize(Decimal('0.001')),
            duplicate_matches=matches,
            review_required=best >= threshold,
        )

    @staticmethod
    def recalculate(submission: UserNewsSubmission, *, save: bool = True) -> DuplicateResult:
        result = DuplicateService.detect(
            DuplicateService._submission_payload(submission),
            exclude_submission_id=submission.id,
            reference_time=submission.created_at,
            include_future=True,
        )
        if save:
            submission.duplicate_score = result.duplicate_score
            submission.duplicate_matches = result.duplicate_matches
            submission.duplicate_flagged = result.review_required
            submission.save(update_fields=[
                'duplicate_score',
                'duplicate_matches',
                'duplicate_flagged',
                'updated_at',
            ])
        return result

    @staticmethod
    def _score(data: dict, submission: UserNewsSubmission) -> tuple[Decimal, dict]:
        incoming_title = DuplicateService._normalize_text(data.get('title'))
        existing_title = DuplicateService._normalize_text(submission.title)
        incoming_description = DuplicateService._normalize_text(data.get('description'))
        existing_description = DuplicateService._normalize_text(submission.description)

        title_character = DuplicateService._sequence_ratio(incoming_title, existing_title)
        title_words = DuplicateService._token_ratio(incoming_title, existing_title)
        title_ratio = max(title_character, title_words)
        description_ratio = max(
            DuplicateService._sequence_ratio(incoming_description, existing_description),
            DuplicateService._token_ratio(incoming_description, existing_description),
        )
        category_ratio = DuplicateService._text_equality_ratio(data.get('category'), submission.category)
        location_ratio = DuplicateService._location_ratio(data, submission)

        score = (
            title_ratio * Decimal('0.50')
            + description_ratio * Decimal('0.30')
            + category_ratio * Decimal('0.05')
            + location_ratio * Decimal('0.15')
        )
        reason = 'similar_content'
        if (
            incoming_title
            and incoming_title == existing_title
            and len(incoming_title) >= DuplicateService.EXACT_TITLE_MIN_LENGTH
        ):
            score = max(score, Decimal('0.950'))
            reason = 'exact_title'
        elif (
            incoming_description
            and incoming_description == existing_description
            and len(incoming_description) >= DuplicateService.EXACT_DESCRIPTION_MIN_LENGTH
        ):
            score = max(score, Decimal('0.900'))
            reason = 'exact_description'
        elif title_ratio >= Decimal('0.90') and description_ratio >= Decimal('0.75'):
            score = max(score, Decimal('0.850'))
            reason = 'similar_title_and_description'

        score = min(score, Decimal('1')).quantize(Decimal('0.001'))
        return score, {
            'reason': reason,
            'title': float(title_ratio.quantize(Decimal('0.001'))),
            'title_words': float(title_words.quantize(Decimal('0.001'))),
            'description': float(description_ratio.quantize(Decimal('0.001'))),
            'category': float(category_ratio),
            'location': float(location_ratio),
        }

    @staticmethod
    def _normalize_text(value) -> str:
        text = unicodedata.normalize('NFKC', str(value or '')).casefold()
        text = ''.join(character for character in text if unicodedata.category(character) != 'Cf')
        text = ''.join(
            character if not unicodedata.category(character).startswith(('P', 'S')) else ' '
            for character in text
        )
        return re.sub(r'\s+', ' ', text).strip()

    @staticmethod
    def _sequence_ratio(left: str, right: str) -> Decimal:
        if not left or not right:
            return Decimal('0')
        return Decimal(str(SequenceMatcher(None, left[:4000], right[:4000]).ratio()))

    @staticmethod
    def _token_ratio(left: str, right: str) -> Decimal:
        left_tokens = set(left.split())
        right_tokens = set(right.split())
        if not left_tokens or not right_tokens:
            return Decimal('0')
        intersection = len(left_tokens & right_tokens)
        return Decimal(str((2 * intersection) / (len(left_tokens) + len(right_tokens))))

    @staticmethod
    def _text_equality_ratio(left, right) -> Decimal:
        left = DuplicateService._normalize_text(left)
        right = DuplicateService._normalize_text(right)
        return Decimal('1') if left and left == right else Decimal('0')

    @staticmethod
    def _location_ratio(data: dict, submission: UserNewsSubmission) -> Decimal:
        canonical_pairs = (
            ('canonical_village', submission.canonical_village_id),
            ('canonical_subdistrict', submission.canonical_subdistrict_id),
            ('canonical_district', submission.canonical_district_id),
            ('canonical_state', submission.canonical_state_id),
        )
        for key, existing_id in canonical_pairs:
            incoming = data.get(key)
            incoming_id = getattr(incoming, 'id', incoming)
            if incoming_id and existing_id and str(incoming_id) == str(existing_id):
                return Decimal('1')

        for key in ('village', 'subdistrict', 'district', 'state'):
            if DuplicateService._text_equality_ratio(data.get(key), getattr(submission, key, '')):
                return Decimal('1')

        try:
            lat = Decimal(str(data.get('location_lat')))
            lon = Decimal(str(data.get('location_lon')))
            existing_lat = Decimal(str(submission.location_lat))
            existing_lon = Decimal(str(submission.location_lon))
        except (TypeError, ValueError, ArithmeticError):
            return Decimal('0')

        max_delta = Decimal(str(getattr(settings, 'UGC_DUPLICATE_LOCATION_DELTA', '0.02')))
        if abs(lat - existing_lat) <= max_delta and abs(lon - existing_lon) <= max_delta:
            return Decimal('1')
        return Decimal('0')

    @staticmethod
    def _submission_payload(submission: UserNewsSubmission) -> dict:
        return {
            'title': submission.title,
            'description': submission.description,
            'category': submission.category,
            'location_lat': submission.location_lat,
            'location_lon': submission.location_lon,
            'village': submission.village,
            'subdistrict': submission.subdistrict,
            'district': submission.district,
            'state': submission.state,
            'canonical_state': submission.canonical_state_id,
            'canonical_district': submission.canonical_district_id,
            'canonical_subdistrict': submission.canonical_subdistrict_id,
            'canonical_village': submission.canonical_village_id,
        }
