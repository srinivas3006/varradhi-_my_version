from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status, serializers
from rest_framework.parsers import JSONParser
from apps.accounts.services import AuthService
from drf_spectacular.utils import extend_schema, OpenApiResponse
from drf_spectacular.types import OpenApiTypes


class RevokeTokenSerializer(serializers.Serializer):
    jti = serializers.CharField(max_length=255)
    exp_seconds = serializers.IntegerField(required=False, default=3600, min_value=0)


class RevokeTokenView(APIView):
    """POST /api/v1/auth/revoke/ — revoke a refresh token by JTI."""
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser]

    @extend_schema(request=RevokeTokenSerializer, responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Revoked')})
    def post(self, request):
        serializer = RevokeTokenSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        jti = serializer.validated_data.get('jti')
        exp = serializer.validated_data.get('exp_seconds', 3600)
        AuthService.revoke_refresh_jti(request.user, jti, int(exp))
        return Response({'message': 'Revoked'}, status=status.HTTP_200_OK)
