"""
Polls admin â€” poll management with live vote statistics.
"""
from django.contrib import admin
from django.utils.html import format_html, format_html_join
from django.db.models import Count
from .models import Poll, PollOption, UserVote
from .services import PollService


class PollOptionInline(admin.TabularInline):
    model = PollOption
    extra = 1
    fields = ['label', 'sort_order', 'vote_count']
    readonly_fields = ['vote_count']
    ordering = ['sort_order']

    def has_add_permission(self, request, obj=None):
        return not (obj and (obj.votes.exists() or obj.total_votes)) and super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return not (obj and (obj.votes.exists() or obj.total_votes)) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return not (obj and (obj.votes.exists() or obj.total_votes)) and super().has_delete_permission(request, obj)


class UserVoteInline(admin.TabularInline):
    """Show recent votes inside poll detail page."""
    model = UserVote
    extra = 0
    readonly_fields = ['user', 'choice', 'created_at']
    fields = ['user', 'choice', 'created_at']
    can_delete = False
    ordering = ['-created_at']
    max_num = 20

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin):

    list_display = [
        'question_truncated', 'options_summary', 'total_votes_display',
        'winner_display', 'is_active', 'is_expired_display',
        'ends_at', 'created_at',
    ]
    list_filter = [
        'is_active',
        ('created_at', admin.DateFieldListFilter),
        ('ends_at', admin.DateFieldListFilter),
    ]
    search_fields = ['question']
    ordering = ['-created_at']
    readonly_fields = [
        'id', 'vote_a_count', 'vote_b_count',
        'vote_bar_display', 'created_at', 'updated_at',
    ]
    list_per_page = 30
    autocomplete_fields = ['article']
    list_select_related = ['article']
    show_full_result_count = False
    fieldsets = (
        ('Poll Content', {
            'fields': ('id', 'question', 'option_a', 'option_b'),
            'description': 'Use inline Poll Options below for multiple-choice polls. option_a/option_b are legacy fallback fields.',
        }),
        ('Link to Article', {
            'fields': ('article',),
            'classes': ('collapse',),
        }),
        ('Settings', {
            'fields': ('is_active', 'ends_at', 'coverage_level', 'state', 'district', 'subdistrict', 'village', 'region'),
        }),
        ('Results', {
            'fields': (
                'vote_a_count', 'vote_b_count', 'vote_bar_display',
            ),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    inlines = [PollOptionInline, UserVoteInline]
    actions = ['close_polls', 'reopen_polls', 'reset_votes']

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and (obj.votes.exists() or obj.total_votes):
            fields += ['question', 'option_a', 'option_b', 'coverage_level', 'state', 'district',
                       'subdistrict', 'village', 'region']
        return fields

    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj and request.method == 'POST':
            # Django's POST change form already runs inside an atomic transaction.
            obj = Poll.objects.select_for_update().get(pk=obj.pk)
        return obj

    # â”€â”€ Computed Columns â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.display(description='Question')
    def question_truncated(self, obj):
        return obj.question[:60] + '...' if len(obj.question) > 60 else obj.question

    @admin.display(description='Options')
    def options_summary(self, obj):
        options = list(obj.options.all()[:4])
        if options:
            labels = ', '.join(option.label for option in options)
            if obj.options.count() > 4:
                labels += ', ...'
            return labels
        return f'A: {obj.option_a} | B: {obj.option_b}'

    @admin.display(description='Total Votes')
    def total_votes_display(self, obj):
        return format_html('<strong>{}</strong>', obj.total_votes)

    @admin.display(description='Leading Option')
    def winner_display(self, obj):
        if obj.total_votes == 0:
            return format_html('<em style="color:gray;">No votes yet</em>')
        options = list(obj.options.all())
        if options:
            winner = max(options, key=lambda option: option.vote_count)
            if sum(1 for option in options if option.vote_count == winner.vote_count) > 1:
                return format_html('<span style="color:orange;">Tie</span>')
            pct = float(obj.get_percentages().get(str(winner.id), 0) or 0)
            return format_html('<span style="color:green;">{} ({}%)</span>', winner.label[:24], f'{pct:.1f}')
        if obj.vote_a_count > obj.vote_b_count:
            pct = float(obj.get_percentages()['option_a'] or 0)
            return format_html('<span style="color:green;">A: {} ({}%)</span>', obj.option_a[:20], f'{pct:.1f}')
        if obj.vote_b_count > obj.vote_a_count:
            pct = float(obj.get_percentages()['option_b'] or 0)
            return format_html('<span style="color:blue;">B: {} ({}%)</span>', obj.option_b[:20], f'{pct:.1f}')
        return format_html('<span style="color:orange;">Tie</span>')

    @admin.display(description='Expired?')
    def is_expired_display(self, obj):
        if obj.is_expired:
            return format_html('<span style="color:red;">âœ— Expired</span>')
        return format_html('<span style="color:green;">âœ“ Active</span>')

    @admin.display(description='Vote Distribution')
    def vote_bar_display(self, obj):
        """Visual vote bar in the detail page."""
        total = obj.total_votes
        if total == 0:
            return 'No votes yet'
        pct = obj.get_percentages()
        options = list(obj.options.all())
        if options:
            rows = format_html_join('', '<div><strong>{}</strong>: {}% ({} votes)</div>',
                ((option.label, pct.get(str(option.id), 0), option.vote_count) for option in options))
            return format_html('<div style="min-width:260px;">{}</div>', rows)
        return format_html(
            '<div style="width:300px;">'
            '<div style="background:#3498db;height:20px;width:{}%;display:inline-block;'
            'border-radius:3px 0 0 3px;"></div>'
            '<div style="background:#e74c3c;height:20px;width:{}%;display:inline-block;'
            'border-radius:0 3px 3px 0;"></div>'
            '<br><small>A: {}% ({} votes) &nbsp; B: {}% ({} votes)</small>'
            '</div>',
            pct['option_a'], pct['option_b'],
            pct['option_a'], obj.vote_a_count,
            pct['option_b'], obj.vote_b_count,
        )

    # â”€â”€ Bulk Actions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.action(description='Close selected polls')
    def close_polls(self, request, queryset):
        updated = 0
        for pk in queryset.values_list('pk', flat=True):
            PollService.manage(pk, 'close')
            updated += 1
        self.message_user(request, f'{updated} poll(s) closed.')

    @admin.action(description='Reopen selected polls')
    def reopen_polls(self, request, queryset):
        updated = 0
        for pk in queryset.values_list('pk', flat=True):
            PollService.manage(pk, 'reopen')
            updated += 1
        self.message_user(request, f'{updated} poll(s) reopened.')

    @admin.action(description='âš ï¸ Reset votes on selected polls')
    def reset_votes(self, request, queryset):
        for poll in queryset:
            PollService.manage(poll.pk, 'reset')
        self.message_user(request, f'Votes reset on {queryset.count()} poll(s).')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('article').prefetch_related('options')

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        self._ensure_legacy_options(form.instance)

    def save_model(self, request, obj, form, change):
        if obj.region_id:
            from .models import PollRegion
            obj.region = PollRegion.objects.select_for_update().get(pk=obj.region_id)
            obj.clean()
        super().save_model(request, obj, form, change)

    def _ensure_legacy_options(self, poll):
        if poll.votes.exists() or poll.total_votes:
            return
        existing = list(poll.options.order_by('sort_order', 'created_at'))
        existing_labels = {option.label.strip().casefold() for option in existing}
        legacy_options = [
            (poll.option_a, 0, poll.vote_a_count),
            (poll.option_b, 1, poll.vote_b_count),
        ]

        created = []
        for label, sort_order, vote_count in legacy_options:
            label = str(label or '').strip()
            if label and label.casefold() not in existing_labels:
                created.append(PollOption(
                    poll=poll,
                    label=label,
                    sort_order=sort_order,
                    vote_count=vote_count,
                ))
                existing_labels.add(label.casefold())
        if created:
            PollOption.objects.bulk_create(created)

        ordered = list(poll.options.order_by('sort_order', 'created_at'))
        legacy_labels = [str(poll.option_a or '').strip(), str(poll.option_b or '').strip()]
        normalized = []
        seen_ids = set()
        for label in legacy_labels:
            if not label:
                continue
            match = next((option for option in ordered if option.id not in seen_ids and option.label.strip().casefold() == label.casefold()), None)
            if match:
                normalized.append(match)
                seen_ids.add(match.id)
        for option in ordered:
            if option.id not in seen_ids:
                normalized.append(option)
                seen_ids.add(option.id)

        updates = []
        for index, option in enumerate(normalized):
            if option.sort_order != index:
                option.sort_order = index
                updates.append(option)
        if updates:
            PollOption.objects.bulk_update(updates, ['sort_order'])


@admin.register(UserVote)
class UserVoteAdmin(admin.ModelAdmin):

    list_display = ['user_email', 'poll_question', 'choice', 'created_at']
    list_filter = [('created_at', admin.DateFieldListFilter)]
    search_fields = ['user__email', 'poll__question']
    readonly_fields = ['id', 'user', 'poll', 'choice', 'created_at']
    ordering = ['-created_at']
    list_select_related = ['user', 'poll', 'option']
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='User')
    def user_email(self, obj):
        if obj.user:
            return obj.user.email
        return obj.voter_key or 'anonymous'

    @admin.display(description='Poll Question')
    def poll_question(self, obj):
        return obj.poll.question[:60]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
