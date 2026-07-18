# MFA Digital Identity System

A secure Multi-Factor Authentication (MFA) system built with Django, Django REST Framework, and JWT.

## MFA Authentication Flow

```
Registration:
  User fills form → API creates account → OTP emailed → User enters OTP → Account verified

Login (2-step MFA):
  Step 1: Enter username + password → API validates → Login OTP emailed
  Step 2: Enter 6-digit OTP → API verifies → JWT tokens issued → Access granted
```

## Setup Instructions

### 1. Create & activate virtual environment
```bash
python -m venv digital_env
source digital_env/bin/activate   # Windows: digital_env\Scripts\activate
```

### 2. Install dependencies
```bash
pip install django djangorestframework djangorestframework-simplejwt pyotp python-dotenv
```

### 3. Configure email (optional for development)
```bash
cp .env.example .env
# Edit .env — leave EMAIL_USE_SMTP=False for console-mode (prints OTP to terminal)
# Set EMAIL_USE_SMTP=True and fill in Gmail credentials for real email delivery
```

### 4. Apply migrations
```bash
python manage.py migrate
```

### 5. Create a superuser (for Django Admin)
```bash
python manage.py createsuperuser
```

### 6. Run the development server
```bash
python manage.py runserver
```

Open http://127.0.0.1:8000/ in your browser.

## Gmail SMTP Setup

1. Enable 2-Step Verification on your Google account
2. Go to Google Account → Security → App Passwords
3. Generate an App Password for "Mail"
4. Set `EMAIL_USE_SMTP=True` and use that App Password in `.env`

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | /api/register/ | Register new user |
| POST | /api/verify-otp/ | Verify email OTP after registration |
| POST | /api/resend-registration-otp/ | Resend registration OTP |
| POST | /api/login/ | Step 1: Verify credentials, send login OTP |
| POST | /api/verify-login-otp/ | Step 2: Verify login OTP, get JWT |
| POST | /api/resend-login-otp/ | Resend login OTP |
| POST | /api/logout/ | Blacklist refresh token |
| GET  | /api/get-profile/ | Get authenticated user profile |
| PUT  | /api/update-profile/ | Update profile |
| PUT  | /api/change-password/ | Change password |
| POST | /api/forgot-password/ | Request password reset OTP |
| POST | /api/verify-reset-otp/ | Verify password reset OTP |
| POST | /api/set-new-password/ | Set new password |
| GET  | /api/view-login-activity/ | View activity log |

## Security Features

- **2-step MFA login**: credentials + email OTP before JWT is issued
- **OTP expiry**: all OTPs expire after 10 minutes
- **Account lockout**: 5 failed login attempts → 15-minute lockout
- **JWT blacklisting**: logout properly invalidates tokens
- **Password strength validation**: min 8 chars, uppercase, digit required
- **Activity logging**: every login attempt and key action is logged with IP
- **Rate throttling**: API endpoints are rate-limited
