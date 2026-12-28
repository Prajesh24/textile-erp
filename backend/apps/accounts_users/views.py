from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core import services as core_services
from apps.core.models import AuditLog

from .models import User
from .permissions import IsAdminRole
from .serializers import LoginSerializer, LogoutSerializer, UserSerializer, UserWriteSerializer


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == status.HTTP_200_OK:
            user = User.objects.get(username=request.data.get("username"))
            core_services.log_audit(
                user=user, action=AuditLog.Action.LOGIN, instance=user, request=request
            )
        return response


class LogoutView(APIView):
    """Blacklists the supplied refresh token."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = LogoutSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            RefreshToken(ser.validated_data["refresh"]).blacklist()
        except TokenError:
            pass  # already invalid/expired: nothing to revoke
        core_services.log_audit(
            user=request.user, action=AuditLog.Action.LOGOUT, instance=request.user, request=request
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserViewSet(viewsets.ModelViewSet):
    """User management (Admin only). Users are deactivated, never deleted."""

    queryset = User.objects.order_by("username")
    permission_classes = [IsAdminRole]
    http_method_names = ["get", "post", "patch", "head", "options"]
    search_fields = ["username", "first_name", "last_name", "email"]
    filterset_fields = ["role", "is_active"]

    def get_serializer_class(self):
        return UserSerializer if self.action in ("list", "retrieve") else UserWriteSerializer

    def perform_create(self, serializer):
        user = serializer.save()
        core_services.log_audit(
            user=self.request.user, action="create", instance=user, request=self.request
        )

    def perform_update(self, serializer):
        before = UserSerializer(serializer.instance).data
        user = serializer.save()
        changes = core_services.diff_instances(before, UserSerializer(user).data)
        if serializer.validated_data.get("password"):
            changes["password"] = ["", "changed"]
        core_services.log_audit(
            user=self.request.user, action="update", instance=user, changes=changes,
            request=self.request,
        )  # fmt: skip
