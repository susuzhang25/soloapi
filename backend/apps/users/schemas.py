from ninja import Schema


class UserOut(Schema):
    id: str
    username: str
    display_name: str | None = None
    email: str | None = None
    role: str = "user"
    status: str = "active"
    balance: str = "0"
    notes: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    last_login_at: int | None = None


class UserCreateIn(Schema):
    username: str
    display_name: str = ""
    email: str = ""
    role: str = "user"
    notes: str = ""
    password: str = ""


class UserUpdateIn(Schema):
    display_name: str | None = None
    email: str | None = None
    role: str | None = None
    notes: str | None = None
    status: str | None = None


class ResetPasswordIn(Schema):
    new_password: str


class LoginIn(Schema):
    username: str
    password: str


class RegisterAdminIn(Schema):
    username: str = ""
    email: str = ""
    password: str
    display_name: str = ""


class AuthOut(Schema):
    token: str
    role: str


class PublicEmailAuthSettingsOut(Schema):
    email_login_enabled: bool = True
    email_registration_enabled: bool = True
    email_code_login_enabled: bool = True
    smtp_configured: bool = False
    resend_configured: bool = False


class EmailCodeRequestIn(Schema):
    email: str
    purpose: str = "register"


class EmailCodeRequestOut(Schema):
    sent: bool = True
    detail: str = ""
    expires_in: int = 0
    expires_at: int | None = None
    product_name: str = "SoloAPI"


class EmailRegisterIn(Schema):
    email: str
    password: str
    code: str
    display_name: str = ""


class EmailCodeLoginIn(Schema):
    email: str
    code: str
