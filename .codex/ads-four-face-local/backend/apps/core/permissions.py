"""
Custom permission classes for role-based access control.
"""
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated


class IsAdminUser(BasePermission):
    """Platform admin — full access."""
    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            request.user.is_admin
        )


class IsContributor(BasePermission):
    """Content contributor — can create blogs and articles."""
    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            (request.user.is_contributor or request.user.is_admin)
        )


def _has_admin_module(user, module):
    return bool(
        user and
        user.is_authenticated and
        (user.is_admin or module in (getattr(user, 'admin_modules', None) or []))
    )


class IsArticleAdmin(BasePermission):
    """Full admins or staff explicitly assigned to the Articles module."""

    def has_permission(self, request, view):
        return _has_admin_module(request.user, 'articles')


class IsUGCAdmin(BasePermission):
    """Full admins or staff explicitly assigned to the UGC module."""

    def has_permission(self, request, view):
        return _has_admin_module(request.user, 'ugc')


class IsContentReferenceReader(BasePermission):
    """Full admins may write; scoped content staff may only read reference data."""

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_admin:
            return True
        modules = getattr(user, 'admin_modules', None) or []
        return request.method in SAFE_METHODS and bool({'articles', 'ugc'} & set(modules))


class IsOwnerOrAdmin(BasePermission):
    """Object-level: only the owner or an admin can modify."""
    def has_object_permission(self, request, view, obj):
        if request.user.is_admin:
            return True
        # Expects object to have a 'user' or 'author' field
        owner = getattr(obj, 'user', None) or getattr(obj, 'author', None)
        return owner == request.user
