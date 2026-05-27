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
    username: str
    password: str
    display_name: str = ""


class AuthOut(Schema):
    token: str
    role: str
