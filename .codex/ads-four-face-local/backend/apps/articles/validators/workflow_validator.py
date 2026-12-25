from dataclasses import dataclass

from apps.articles.models import Article


class ArticleWorkflowTransitionError(ValueError):
    pass


@dataclass(frozen=True)
class ArticleWorkflowTransition:
    old_status: str
    new_status: str


ALLOWED_TRANSITIONS = {
    Article.StatusChoice.DRAFT: {Article.StatusChoice.IN_REVIEW},
    Article.StatusChoice.IN_REVIEW: {
        Article.StatusChoice.APPROVED,
        Article.StatusChoice.REJECTED,
    },
    Article.StatusChoice.APPROVED: {Article.StatusChoice.PUBLISHED},
    Article.StatusChoice.PUBLISHED: {Article.StatusChoice.ARCHIVED},
}


def validate_transition(old_status: str, new_status: str) -> ArticleWorkflowTransition:
    allowed = ALLOWED_TRANSITIONS.get(old_status, set())
    if new_status not in allowed:
        raise ArticleWorkflowTransitionError(f'Invalid article workflow transition: {old_status} -> {new_status}.')
    return ArticleWorkflowTransition(old_status=old_status, new_status=new_status)
