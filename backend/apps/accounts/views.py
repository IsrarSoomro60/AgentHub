from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, Throttled
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core.tenancy import HasOrgRole, TenantViewSetMixin

from . import deletion, lockout, plans
from . import serializers as s
from .emails import send_password_reset_email, send_verification_email
from .models import Membership, User
from .tokens import decode_uid, read_email_verification_token


def issue_tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def auth_payload(user):
    return {
        "user": s.UserSerializer(user).data,
        "organizations": s.MembershipSerializer(
            user.memberships.select_related("organization__plan"), many=True
        ).data,
    }


class ScopedThrottleMixin:
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


class RegisterView(ScopedThrottleMixin, APIView):
    """Create account + organization (user becomes owner) and send a verification email."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=s.RegisterSerializer, responses={201: OpenApiResponse(description="user, organizations and tokens")})
    def post(self, request):
        from apps.platformadmin import sysconfig

        if not sysconfig.get("signups_enabled"):
            raise PermissionDenied("Registration is closed at the moment.")
        ser = s.RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = ser.save()
        send_verification_email(user)
        return Response({**auth_payload(user), "tokens": issue_tokens(user)}, status=status.HTTP_201_CREATED)


class LoginSerializer(TokenObtainPairSerializer):
    username_field = "email"

    def validate(self, attrs):
        attrs["email"] = attrs.get("email", "").lower()
        data = super().validate(attrs)
        return {"tokens": data, **auth_payload(self.user)}


class LoginView(ScopedThrottleMixin, TokenObtainPairView):
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        data = request.data if hasattr(request.data, "get") else {}
        email, ip = data.get("email"), lockout.client_ip(request)
        lockout.check_login(email, ip)
        try:
            response = super().post(request, *args, **kwargs)
        except AuthenticationFailed:
            lockout.record_failure(email, ip)
            raise
        lockout.record_success(email, ip)
        return response


class LogoutView(APIView):
    """Blacklists the refresh token so it can no longer be used."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=s.LogoutSerializer, responses={204: None})
    def post(self, request):
        ser = s.LogoutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            RefreshToken(ser.validated_data["refresh"]).blacklist()
        except TokenError:
            pass  # already invalid/expired: nothing to revoke
        return Response(status=status.HTTP_204_NO_CONTENT)


class VerifyEmailView(ScopedThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=s.VerifyEmailSerializer, responses={200: OpenApiResponse(description="Email verified.")})
    def post(self, request):
        ser = s.VerifyEmailSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        payload = read_email_verification_token(ser.validated_data["token"])
        user = User.objects.filter(pk=payload["uid"], email=payload["email"]).first() if payload else None
        if user is None:
            return Response({"detail": "Invalid or expired verification link."}, status=400)
        if not user.email_verified:
            user.email_verified = True
            user.save(update_fields=["email_verified"])
        return Response({"detail": "Email verified."})


class ResendVerificationView(ScopedThrottleMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: OpenApiResponse(description="Verification email sent.")})
    def post(self, request):
        if request.user.email_verified:
            return Response({"detail": "Email is already verified."})
        if not lockout.allow_email_action("verify", request.user.email):
            raise Throttled(wait=3600, detail="Too many verification emails. Try again later.")
        if not send_verification_email(request.user):
            return Response({"detail": "The email could not be sent right now. Please try again in a few minutes."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"detail": "Verification email sent."})


class ForgotPasswordView(ScopedThrottleMixin, APIView):
    """Always answers 200 so it cannot be used to discover which emails are registered."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=s.EmailSerializer, responses={200: OpenApiResponse(description="Always 200")})
    def post(self, request):
        ser = s.EmailSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=ser.validated_data["email"], is_active=True).first()
        if user and lockout.allow_email_action("reset", user.email):  # past the allowance: same answer, no email
            send_password_reset_email(user)
        return Response({"detail": "If that email exists, a reset link has been sent."})


class ResetPasswordView(ScopedThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=s.PasswordResetConfirmSerializer, responses={200: OpenApiResponse(description="Password reset.")})
    def post(self, request):
        from django.contrib.auth import password_validation
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework.exceptions import ValidationError

        ser = s.PasswordResetConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        pk = decode_uid(d["uid"])
        user = User.objects.filter(pk=pk).first() if pk else None
        if user is None or not default_token_generator.check_token(user, d["token"]):
            return Response({"detail": "Invalid or expired reset link."}, status=400)
        try:
            password_validation.validate_password(d["new_password"], user)
        except DjangoValidationError as exc:  # a weak password is the person's mistake (400), not a server error
            raise ValidationError({"new_password": list(exc.messages)})
        user.set_password(d["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Password has been reset."})


class MeView(generics.RetrieveUpdateDestroyAPIView):
    """Current user's profile and organizations. DELETE (with the password) deletes the account for good."""

    serializer_class = s.UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user

    def retrieve(self, request, *args, **kwargs):
        return Response(auth_payload(request.user))

    @extend_schema(request=s.ConfirmPasswordSerializer, responses={204: None})
    def delete(self, request, *args, **kwargs):
        ser = s.ConfirmPasswordSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        user = request.user
        if user.is_superuser:
            raise PermissionDenied("Platform admin accounts cannot delete themselves; another admin must remove the account.")
        stuck = deletion.blockers(user)
        if stuck:
            return Response(
                {"detail": "Hand over ownership first: other people still belong to these organizations.", "organizations": [o.name for o in stuck]},
                status=status.HTTP_409_CONFLICT,
            )
        deletion.delete_account(user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=s.ChangePasswordSerializer, responses={200: OpenApiResponse(description="Password changed.")})
    def post(self, request):
        ser = s.ChangePasswordSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        request.user.set_password(ser.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "Password changed. Please log in again on other devices."})


class OrganizationView(generics.RetrieveUpdateDestroyAPIView):
    """Company / business profile of the active organization. Updating requires admin or owner; DELETE needs the owner's password."""

    serializer_class = s.OrganizationSerializer
    permission_classes = [HasOrgRole]

    @property
    def required_role(self):
        method = self.request.method
        if method == "DELETE":
            return Membership.Role.OWNER
        return Membership.Role.VIEWER if method == "GET" else Membership.Role.ADMIN

    def get_object(self):
        return self.request.organization

    @extend_schema(request=s.ConfirmPasswordSerializer, responses={204: None})
    def delete(self, request, *args, **kwargs):
        ser = s.ConfirmPasswordSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        deletion.delete_organization(request.organization, by_user=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MemberViewSet(
    TenantViewSetMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Team members of the active organization. Changing roles / removing members needs admin."""

    queryset = Membership.objects.select_related("user").order_by("created_at")
    serializer_class = s.MemberSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]

    @property
    def required_role(self):
        return Membership.Role.VIEWER if self.request.method == "GET" else Membership.Role.ADMIN

    def _guard(self, target, new_role=None):
        actor = self.request.membership
        owners = Membership.objects.filter(organization=target.organization, role=Membership.Role.OWNER)
        if (target.role == Membership.Role.OWNER or new_role == Membership.Role.OWNER) and (
            actor.role != Membership.Role.OWNER
        ):
            raise PermissionDenied("Only an owner can change owner roles.")
        if target.role == Membership.Role.OWNER and new_role != Membership.Role.OWNER and owners.count() <= 1:
            raise PermissionDenied("An organization must keep at least one owner.")

    @transaction.atomic
    def perform_update(self, serializer):
        self._guard(serializer.instance, serializer.validated_data.get("role"))
        serializer.save()

    @transaction.atomic
    def perform_destroy(self, instance):
        self._guard(instance, new_role=None)
        instance.delete()


class PlanView(APIView):
    """The organization's plan, its limits and what it has used (any member can see it). Limits only block when PLAN_LIMITS_ENFORCED is on."""

    permission_classes = [HasOrgRole]

    @extend_schema(responses=dict)
    def get(self, request):
        return Response(plans.report(request.organization))
