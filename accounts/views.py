from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from django.contrib.auth import authenticate
from django.core.mail import send_mail
from django.conf import settings
from django.utils import timezone
from .models import CustomUser, Profile, ActivityLog
from .serializers import (
    RegisterSerializer, UpdateUserProfileSerializer, UserProfileSerializer,
    ChangePasswordSerializer, ResetPasswordRequestSerializer, VerifyOTPSerializer,
    SetNewPasswordSerializer, LoginSerializer, LoginOTPVerifySerializer,
    LogoutSerializer, LoginActivitySerializer,
)
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework import status
from django.contrib.auth.hashers import check_password
import pyotp
import random
import string
import datetime


# ─── Helpers ──────────────────────────────────────────────────────────────────

def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def log_activity(user, action, ip, success):
    ActivityLog.objects.create(
        user=user,
        action=action,
        ip_address=ip,
        was_successful=success,
    )


def generate_otp():
    """Generate a secure 6-digit OTP."""
    return ''.join(random.choices(string.digits, k=6))


def get_tokens_for_user(user):
    refresh = RefreshToken.for_user(user)
    return {
        'refresh': str(refresh),
        'access': str(refresh.access_token),
    }


def send_otp_email(subject, otp, recipient_email, context=""):
    body = f"""
Hello,

{context}

Your One-Time Password (OTP) is:

    {otp}

This OTP is valid for 10 minutes. Do not share it with anyone.

If you did not request this, please ignore this email or contact support.

— Digital Identity System
"""
    send_mail(
        subject,
        body,
        settings.DEFAULT_FROM_EMAIL,
        [recipient_email],
        fail_silently=False,
    )


OTP_EXPIRY_MINUTES = 1


# ─── Registration ─────────────────────────────────────────────────────────────

class RegisterUser(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()

            # Generate OTP and store on profile
            otp = generate_otp()
            profile = user.profile
            profile.otp = otp
            profile.otp_created_at = timezone.now()
            profile.save()

            try:
                send_otp_email(
                    "Email Verification OTP",
                    otp,
                    user.email,
                    "Thank you for registering. Please verify your email address.",
                )
            except Exception as e:
                user.delete()
                return Response(
                    {"error": "Failed to send verification email. Please try again."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            log_activity(user, "Registration initiated", get_client_ip(request), True)
            return Response(
                {"message": "Registration successful. Check your email for the OTP."},
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ─── Registration OTP Verification ────────────────────────────────────────────

class VerifyOTP(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        otp = request.data.get("otp", "").strip()

        if not username or not otp:
            return Response({"error": "Username and OTP are required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        if user.is_email_verified:
            return Response({"message": "Account already verified. Please login."}, status=status.HTTP_200_OK)

        profile = user.profile
        if not profile.otp or not profile.otp_created_at:
            return Response({"error": "No OTP found. Please request a new one."}, status=status.HTTP_400_BAD_REQUEST)

        # Check expiry
        elapsed = timezone.now() - profile.otp_created_at
        if elapsed.total_seconds() > OTP_EXPIRY_MINUTES * 60:
            profile.otp = None
            profile.otp_created_at = None
            profile.save()
            return Response({"error": "OTP has expired. Please request a new OTP."}, status=status.HTTP_400_BAD_REQUEST)

        if profile.otp != otp:
            log_activity(user, "Failed email OTP verification", get_client_ip(request), False)
            return Response({"error": "Invalid OTP. Please try again."}, status=status.HTTP_400_BAD_REQUEST)

        # Success
        user.is_email_verified = True
        user.save(update_fields=['is_email_verified'])
        profile.otp = None
        profile.otp_created_at = None
        profile.save()

        log_activity(user, "Email verified successfully", get_client_ip(request), True)
        return Response({"message": "Email verified successfully! You can now login."}, status=status.HTTP_200_OK)


class ResendRegistrationOTP(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        if not username:
            return Response({"error": "Username is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        if user.is_email_verified:
            return Response({"message": "Account already verified."}, status=status.HTTP_200_OK)

        otp = generate_otp()
        profile = user.profile
        profile.otp = otp
        profile.otp_created_at = timezone.now()
        profile.save()

        try:
            send_otp_email("New Verification OTP", otp, user.email, "A new OTP has been generated for your account.")
        except Exception:
            return Response({"error": "Failed to send OTP. Please try again."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({"message": "A new OTP has been sent to your email."}, status=status.HTTP_200_OK)


# ─── Login (MFA: Step 1 – credentials, Step 2 – OTP) ─────────────────────────

class LoginUser(APIView):
    """Step 1: Verify credentials, send login OTP."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        username = serializer.validated_data['username']
        password = serializer.validated_data['password']
        ip = get_client_ip(request)

        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return Response({"error": "Invalid username or password."}, status=status.HTTP_401_UNAUTHORIZED)

        # Check lockout
        if user.is_account_locked():
            remaining = int((user.locked_until - timezone.now()).total_seconds() / 60) + 1
            log_activity(user, "Login attempt on locked account", ip, False)
            return Response(
                {"error": f"Account is temporarily locked due to multiple failed attempts. Try again in {remaining} minute(s)."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Verify password
        if not user.check_password(password):
            user.increment_failed_login()
            log_activity(user, "Failed login - wrong password", ip, False)
            attempts_left = max(0, 5 - user.failed_login_attempts)
            if user.is_locked:
                return Response(
                    {"error": "Too many failed attempts. Account locked for 15 minutes."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            return Response(
                {"error": f"Invalid username or password. {attempts_left} attempt(s) remaining."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_email_verified:
            return Response(
                {"error": "Email not verified. Please verify your email before logging in."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not user.is_active:
            return Response({"error": "This account is inactive."}, status=status.HTTP_403_FORBIDDEN)

        # Credentials OK – generate and send login OTP (MFA step 2)
        otp = generate_otp()
        user.login_otp = otp
        user.login_otp_created_at = timezone.now()
        user.login_otp_verified = False
        user.save(update_fields=['login_otp', 'login_otp_created_at', 'login_otp_verified'])

        try:
            send_otp_email(
                "Login Verification OTP",
                otp,
                user.email,
                "A login attempt was made on your account. Please enter the OTP to complete login.",
            )
        except Exception:
            return Response({"error": "Failed to send OTP email. Please try again."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        log_activity(user, "Login credentials verified – OTP sent", ip, True)
        return Response(
            {"message": "Credentials verified. An OTP has been sent to your email. Please verify to complete login."},
            status=status.HTTP_200_OK,
        )


class VerifyLoginOTP(APIView):
    """Step 2: Verify login OTP, issue JWT tokens."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginOTPVerifySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        username = serializer.validated_data['username']
        otp = serializer.validated_data['otp']
        ip = get_client_ip(request)

        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        if not user.login_otp or not user.login_otp_created_at:
            return Response({"error": "No pending login OTP. Please start the login process again."}, status=status.HTTP_400_BAD_REQUEST)

        # Check expiry
        elapsed = timezone.now() - user.login_otp_created_at
        if elapsed.total_seconds() > OTP_EXPIRY_MINUTES * 60:
            user.login_otp = None
            user.login_otp_created_at = None
            user.save(update_fields=['login_otp', 'login_otp_created_at'])
            return Response({"error": "OTP has expired. Please login again."}, status=status.HTTP_400_BAD_REQUEST)

        if user.login_otp != otp:
            log_activity(user, "Failed login OTP verification", ip, False)
            return Response({"error": "Invalid OTP. Please try again."}, status=status.HTTP_400_BAD_REQUEST)

        # OTP valid – clear it, issue tokens
        user.login_otp = None
        user.login_otp_created_at = None
        user.login_otp_verified = True
        user.reset_failed_login()

        tokens = get_tokens_for_user(user)
        log_activity(user, "Login successful (MFA completed)", ip, True)
        return Response(
            {"message": "Login successful.", "tokens": tokens},
            status=status.HTTP_200_OK,
        )


class ResendLoginOTP(APIView):
    """Resend login OTP (only valid if user already passed credential check)."""
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get("username", "").strip()
        if not username:
            return Response({"error": "Username is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        if not user.login_otp_created_at:
            return Response({"error": "No active login session. Please login first."}, status=status.HTTP_400_BAD_REQUEST)

        otp = generate_otp()
        user.login_otp = otp
        user.login_otp_created_at = timezone.now()
        user.save(update_fields=['login_otp', 'login_otp_created_at'])

        try:
            send_otp_email("Resent Login OTP", otp, user.email, "Here is your new login OTP.")
        except Exception:
            return Response({"error": "Failed to send OTP."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({"message": "A new login OTP has been sent to your email."}, status=status.HTTP_200_OK)


# ─── Profile ──────────────────────────────────────────────────────────────────

class GetUserProfile(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = UserProfileSerializer(request.user)
        return Response(serializer.data)


class UpdateUserProfile(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request):
        serializer = UpdateUserProfileSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            log_activity(request.user, "Profile updated", get_client_ip(request), True)
            return Response({"message": "Profile updated successfully!"})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ─── Password Management ──────────────────────────────────────────────────────

class ChangePassword(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        if serializer.is_valid():
            if not check_password(serializer.validated_data['old_password'], request.user.password):
                return Response({"error": "Incorrect old password."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.set_password(serializer.validated_data['new_password'])
            request.user.save()
            log_activity(request.user, "Password changed", get_client_ip(request), True)
            return Response({"message": "Password changed successfully!"})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class RequestPasswordReset(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResetPasswordRequestSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            try:
                user = CustomUser.objects.get(email=email)
                otp = generate_otp()
                profile = user.profile
                profile.otp = otp
                profile.otp_created_at = timezone.now()
                profile.save()
                send_otp_email("Password Reset OTP", otp, email, "A password reset was requested for your account.")
                return Response({"message": "Password reset OTP sent to your email."})
            except CustomUser.DoesNotExist:
                # Return same message to prevent email enumeration
                return Response({"message": "If this email exists, a reset OTP has been sent."})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class VerifyResetOTP(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            otp = serializer.validated_data['otp']
            try:
                user = CustomUser.objects.get(email=email)
                profile = user.profile
                if not profile.otp or not profile.otp_created_at:
                    return Response({"error": "No OTP found. Please request again."}, status=status.HTTP_400_BAD_REQUEST)
                elapsed = timezone.now() - profile.otp_created_at
                if elapsed.total_seconds() > OTP_EXPIRY_MINUTES * 60:
                    return Response({"error": "OTP has expired. Please request a new one."}, status=status.HTTP_400_BAD_REQUEST)
                if profile.otp != otp:
                    return Response({"error": "Invalid OTP."}, status=status.HTTP_400_BAD_REQUEST)
                return Response({"message": "OTP verified successfully."})
            except CustomUser.DoesNotExist:
                return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class SetNewPassword(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = SetNewPasswordSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            otp = serializer.validated_data['otp']
            try:
                user = CustomUser.objects.get(email=email)
                profile = user.profile
                if not profile.otp or not profile.otp_created_at:
                    return Response({"error": "No OTP found. Please request a reset again."}, status=status.HTTP_400_BAD_REQUEST)
                elapsed = timezone.now() - profile.otp_created_at
                if elapsed.total_seconds() > OTP_EXPIRY_MINUTES * 60:
                    return Response({"error": "OTP has expired. Please request a new one."}, status=status.HTTP_400_BAD_REQUEST)
                if profile.otp != otp:
                    return Response({"error": "Invalid OTP."}, status=status.HTTP_400_BAD_REQUEST)
                user.set_password(serializer.validated_data['new_password'])
                user.save()
                profile.otp = None
                profile.otp_created_at = None
                profile.save()
                log_activity(user, "Password reset via OTP", get_client_ip(request), True)
                return Response({"message": "Password reset successfully! You can now login."})
            except CustomUser.DoesNotExist:
                return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ─── Account Actions ──────────────────────────────────────────────────────────

class DeleteAccount(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        user = request.user
        log_activity(user, "Account deleted", get_client_ip(request), True)
        user.delete()
        return Response({"message": "Account deleted successfully."})


class Logout(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        if serializer.is_valid():
            try:
                token = RefreshToken(serializer.validated_data['refresh'])
                token.blacklist()
                if request.user.is_authenticated:
                    log_activity(request.user, "Logged out", get_client_ip(request), True)
                return Response({"message": "Successfully logged out."})
            except Exception as e:
                return Response({"error": "Invalid or expired token."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ViewLoginActivity(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        activities = ActivityLog.objects.filter(user=request.user).order_by('-timestamp')[:50]
        serializer = LoginActivitySerializer(activities, many=True)
        return Response(serializer.data)
