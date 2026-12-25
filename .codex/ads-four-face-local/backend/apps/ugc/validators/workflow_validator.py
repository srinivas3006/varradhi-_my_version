from dataclasses import dataclass

from apps.ugc.models import UserNewsSubmission


class WorkflowTransitionError(ValueError):
    pass


@dataclass(frozen=True)
class WorkflowTransition:
    old_status: str
    new_status: str


ALLOWED_TRANSITIONS = {
    UserNewsSubmission.Status.PENDING: {
        UserNewsSubmission.Status.PENDING_REVIEW,
    },
    UserNewsSubmission.Status.PENDING_REVIEW: {
        UserNewsSubmission.Status.UNDER_REVIEW,
        UserNewsSubmission.Status.APPROVED,
        UserNewsSubmission.Status.REJECTED,
        UserNewsSubmission.Status.FLAGGED,
    },
    UserNewsSubmission.Status.UNDER_REVIEW: {
        UserNewsSubmission.Status.APPROVED,
        UserNewsSubmission.Status.REJECTED,
        UserNewsSubmission.Status.FLAGGED,
    },
    UserNewsSubmission.Status.FLAGGED: {
        UserNewsSubmission.Status.UNDER_REVIEW,
        UserNewsSubmission.Status.APPROVED,
        UserNewsSubmission.Status.REJECTED,
    },
    UserNewsSubmission.Status.APPROVED: {
        UserNewsSubmission.Status.UNPUBLISHED,
    },
    UserNewsSubmission.Status.UNPUBLISHED: {
        UserNewsSubmission.Status.APPROVED,
    },
    UserNewsSubmission.Status.REJECTED: {
        UserNewsSubmission.Status.UNDER_REVIEW,
    },
}


def validate_transition(old_status: str, new_status: str) -> WorkflowTransition:
    allowed = ALLOWED_TRANSITIONS.get(old_status, set())
    if new_status not in allowed:
        raise WorkflowTransitionError(f'Invalid workflow transition: {old_status} -> {new_status}.')
    return WorkflowTransition(old_status=old_status, new_status=new_status)
