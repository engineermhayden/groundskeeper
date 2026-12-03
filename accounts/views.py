"""
Auth + RBAC API and the HTML landing pages for email links.

API (`/api/auth/`): signup, login, logout, current user, resend activation,
password-reset request/confirm, all DRF APIViews returning JSON.

HTML (`/auth/`): the activation and password-reset link targets that users
reach from their email, rendered as small server pages.

Auth model: session + CSRF. Login gates on confirmed email + active org;
password reset refuses to act on unconfirmed accounts (those are nudged back
to activation instead).
"""
from __future__ import annotations

from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.tokens import default_token_generator
from django.conf import settings
from django.shortcuts import redirect
from django.utils.encoding import force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode
from django.views.generic import TemplateView
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.ui_access import RolePermissionRequiredMixin

from .emails import send_activation_email, send_password_reset_email
from .models import User
from .permissions import HasRolePermission, IsActiveOrgMember
from .serializers import (
    LoginSerializer,
    OrganizationSettingsSerializer,
    OrgUserCreateSerializer,
    OrgUserSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    ProfileUpdateSerializer,
    ResendActivationSerializer,
    SignupSerializer,
    UserSerializer,
)
from .tokens import account_activation_token

# Generic message that avoids leaking which emails are registered.
_GENERIC_EMAIL_MSG = (
    "If an account matches that email, we've sent the next steps to it."
)


def _user_from_uid(uidb64: str):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        return User.objects.filter(pk=uid).first()
    except (TypeError, ValueError, OverflowError):
        return None


class SignupView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        send_activation_email(user, request)
        return Response(
            {
                "detail": "Account created. Check your email to activate it.",
                "email": user.email,
            },
            status=status.HTTP_201_CREATED,
        )


class ResendActivationView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResendActivationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = User.objects.normalize_email(serializer.validated_data["email"])
        user = User.objects.filter(email__iexact=email).first()
        if user is not None and not user.email_confirmed:
            send_activation_email(user, request)
        return Response({"detail": _GENERIC_EMAIL_MSG}, status=status.HTTP_200_OK)


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        django_login(request, user)
        return Response(UserSerializer(user).data, status=status.HTTP_200_OK)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        django_logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        serializer = ProfileUpdateSerializer(
            request.user, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserSerializer(request.user).data)


class PasswordChangeView(APIView):
    """Let a signed-in user change their own password (keeps them logged in)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PasswordChangeSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        # Keep the current session valid after the password hash changes.
        update_session_auth_hash(request, user)
        return Response({"detail": "Your password has been updated."})


class OrgUsersView(APIView):
    """List active users in the caller's organization (for assignee pickers)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        org_id = getattr(request.user, "organization_id", None)
        qs = User.objects.filter(is_active=True)
        if org_id is not None:
            qs = qs.filter(organization_id=org_id)
        users = qs.select_related("role").order_by("email")
        data = [
            {
                "id": u.id,
                "email": u.email,
                "display_name": (u.get_full_name() or "").strip() or u.email,
                "role": getattr(u.role, "slug", None),
            }
            for u in users
        ]
        return Response(data)



class OrgUserManagementView(APIView):
    """List and create members of the caller's organization.

    Restricted to roles holding the ``manage-users`` permission (CFO, Owner
    and General Manager in the seed data). CFO/Owner hold every permission;
    General Manager is granted ``manage-users`` explicitly. Created users are
    scoped to the admin's own organization and assigned the chosen role.
    """

    permission_classes = [IsActiveOrgMember, HasRolePermission]
    required_permission = "manage-users"

    def _org(self, request):
        return getattr(request.user, "organization", None)

    def get(self, request):
        org = self._org(request)
        if org is None:
            return Response(
                {"detail": "You don't belong to an organization."},
                status=status.HTTP_404_NOT_FOUND,
            )
        users = (
            User.objects.filter(organization_id=org.id)
            .select_related("role")
            .order_by("first_name", "last_name", "email")
        )
        return Response(OrgUserSerializer(users, many=True).data)

    def post(self, request):
        org = self._org(request)
        if org is None:
            return Response(
                {"detail": "You don't belong to an organization."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = OrgUserCreateSerializer(
            data=request.data, context={"organization": org, "request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(
            OrgUserSerializer(user).data, status=status.HTTP_201_CREATED
        )


class OrganizationSettingsView(APIView):
    """Read or update the caller's tenant settings (name + brand logo).

    Any active member may read; only org admins (CFO/Owner via the
    ``manage-organization`` permission, or platform staff) may write.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _org(self, request):
        return getattr(request.user, "organization", None)

    def get(self, request):
        org = self._org(request)
        if org is None:
            return Response(
                {"detail": "You don't belong to an organization."},
                status=status.HTTP_404_NOT_FOUND,
            )
        data = OrganizationSettingsSerializer(org, context={"request": request}).data
        data["can_manage"] = bool(request.user.is_org_admin)
        return Response(data)

    def patch(self, request):
        org = self._org(request)
        if org is None:
            return Response(
                {"detail": "You don't belong to an organization."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if not request.user.is_org_admin:
            return Response(
                {"detail": "You don't have permission to change organization settings."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = OrganizationSettingsSerializer(
            org, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        data = serializer.data
        data["can_manage"] = True
        return Response(data)



class ActivateView(APIView):
    """Confirm an account from the activation token (also used by the HTML page)."""

    permission_classes = [AllowAny]

    def post(self, request, uidb64, token):
        user = _user_from_uid(uidb64)
        if user is None or not account_activation_token.check_token(user, token):
            return Response(
                {"detail": "This activation link is invalid or has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.confirm_email()
        return Response({"detail": "Your account is now active."})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = User.objects.normalize_email(serializer.validated_data["email"])
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None:
            if not user.email_confirmed:
                # Unactivated accounts can't reset, resend activation instead.
                send_activation_email(user, request)
                return Response(
                    {
                        "detail": "This account isn't activated yet. "
                        "We've re-sent your activation email.",
                        "code": "not_activated",
                    },
                    status=status.HTTP_200_OK,
                )
            send_password_reset_email(user, request)
        return Response({"detail": _GENERIC_EMAIL_MSG}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = _user_from_uid(serializer.validated_data["uid"])
        token = serializer.validated_data["token"]
        if user is None or not default_token_generator.check_token(user, token):
            return Response(
                {"detail": "This reset link is invalid or has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not user.email_confirmed:
            return Response(
                {"detail": "This account isn't activated yet."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Your password has been reset."})


# ---------------------------------------------------------------------------
# HTML landing pages reached from email links
# ---------------------------------------------------------------------------
class AccountActivatePage(TemplateView):
    """Activates the account from the email link and shows the result."""

    template_name = "accounts/activate.html"

    def get_context_data(self, uidb64, token, **kwargs):
        context = super().get_context_data(**kwargs)
        user = _user_from_uid(uidb64)
        if user is not None and account_activation_token.check_token(user, token):
            user.confirm_email()
            context["success"] = True
        else:
            context["success"] = False
        return context


class PasswordResetPage(TemplateView):
    """Renders a minimal set-new-password form bound to the email token."""

    template_name = "accounts/password_reset.html"

    def get_context_data(self, uidb64, token, **kwargs):
        context = super().get_context_data(**kwargs)
        user = _user_from_uid(uidb64)
        context["valid"] = bool(
            user is not None
            and user.email_confirmed
            and default_token_generator.check_token(user, token)
        )
        context["uidb64"] = uidb64
        context["token"] = token
        return context


class LoginPage(TemplateView):
    """Branded HTML sign-in form (posts to ``/api/auth/login/`` via fetch).

    This is the target of ``settings.LOGIN_URL``, the page every protected
    ``/app/*`` view bounces unauthenticated users to. Already-authenticated
    users are sent straight on to their destination.
    """

    template_name = "accounts/login.html"

    def _safe_next(self, request):
        candidate = request.GET.get("next") or ""
        if candidate and url_has_allowed_host_and_scheme(
            candidate,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return candidate
        return settings.LOGIN_REDIRECT_URL

    def get(self, request, *args, **kwargs):
        next_url = self._safe_next(request)
        if request.user.is_authenticated:
            return redirect(next_url)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["next"] = self._safe_next(self.request)
        return context


class ProfilePage(TemplateView):
    """Authenticated self-service profile + password page."""

    template_name = "accounts/profile.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        return super().dispatch(request, *args, **kwargs)


class OrgSettingsPage(TemplateView):
    """Tenant settings page. Read-only for members; editable for org admins."""

    template_name = "accounts/settings.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        return super().dispatch(request, *args, **kwargs)


class TeamPage(RolePermissionRequiredMixin, TemplateView):
    """Team management page: add members and assign their role + profile.

    Gated on the ``manage-users`` permission (CFO, Owner and General Manager
    in the seed data) via the shared ``RolePermissionRequiredMixin``.
    """

    template_name = "accounts/team.html"
    nav_permission_key = "team"


class OrganizationLogoView(APIView):
    permission_classes = [IsActiveOrgMember]

    def get(self, request):
        from core.private_files import private_file
        return private_file(request.user.organization.logo.name)
