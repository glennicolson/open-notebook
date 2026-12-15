"""Request and response models of accounts, sharing, access keys, the audit
log, authenticator apps and single sign-on (ADR-028, ADR-029, ADR-030)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from api.models import LoginResponse

Role = Literal["admin", "editor", "viewer"]
ShareRole = Literal["viewer", "editor"]
NotebookRole = Literal["viewer", "editor", "owner"]
Scope = Literal["read", "write", "admin"]
_READ: Scope = "read"


# --- users ------------------------------------------------------------------------


class AuthStatusResponse(BaseModel):
    """GET /api/auth/status: what the sign-in page must ask for. Public, so it
    says nothing about the accounts themselves."""

    auth_enabled: bool
    username_required: bool = False
    setup_available: bool = False
    sso_available: bool = False
    sso_name: Optional[str] = None
    message: str


class UserInfo(BaseModel):
    id: str
    username: str
    display_name: str
    email: Optional[str] = None
    role: Role
    disabled: bool
    has_password: bool
    setup_pending: bool = Field(
        ..., description="A one-time setup code is waiting to be used"
    )
    setup_code_expires: Optional[datetime] = None
    second_step: bool = Field(
        False, description="Signing in takes a passkey or an app code"
    )
    sso: bool = Field(False, description="Linked to the single sign-on provider")
    created: Optional[datetime] = None
    last_login: Optional[datetime] = None


class UserListResponse(BaseModel):
    users: List[UserInfo]


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    display_name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(None, max_length=254)
    role: Role = "viewer"
    current_password: Optional[str] = Field(
        None,
        max_length=1024,
        description="Your password, asked again to create an admin",
    )


class UserUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(
        None, max_length=254, description="Empty text removes it"
    )
    role: Optional[Role] = None
    disabled: Optional[bool] = None
    current_password: Optional[str] = Field(
        None,
        max_length=1024,
        description="Your password, asked again to make someone an admin",
    )


class UserDeleteRequest(BaseModel):
    reassign_to: str = Field(
        ..., description="User who takes over the notebooks, sources and notes"
    )
    current_password: Optional[str] = Field(None, max_length=1024)


class SetupCodeResponse(BaseModel):
    user: UserInfo
    setup_code: Optional[str] = Field(
        None,
        description="One-time code for the user to choose a password with. Shown once.",
    )
    setup_url_path: Optional[str] = Field(
        None, description="Path of the page where the code is used"
    )


class SetupCodeRequest(BaseModel):
    current_password: Optional[str] = Field(None, max_length=1024)


class AccountSetupRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    setup_code: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=1024)


class ProfileUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(
        None, max_length=254, description="Empty text removes it; null keeps it"
    )


class UserDirectoryEntry(BaseModel):
    id: str
    username: str
    display_name: str


class UserDirectoryResponse(BaseModel):
    users: List[UserDirectoryEntry]


class SignedOutResponse(BaseModel):
    revoked: int


# --- sessions -------------------------------------------------------------------


class SessionEntry(BaseModel):
    id: str
    created: Optional[datetime] = None
    last_used: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    method: str = "password"
    client: Optional[str] = None
    current: bool = False


class SessionListResponse(BaseModel):
    sessions: List[SessionEntry]


# --- access keys ----------------------------------------------------------------


class AccessKeyInfo(BaseModel):
    id: str
    name: str
    hint: str = Field(..., description="Last four characters of the key")
    scopes: List[Scope]
    notebook_ids: Optional[List[str]] = Field(
        None, description="The notebooks the key is limited to; null for all"
    )
    expires_at: Optional[datetime] = None
    created: Optional[datetime] = None
    last_used: Optional[datetime] = None
    expired: bool = False
    user_id: Optional[str] = None
    username: Optional[str] = None


class AccessKeyListResponse(BaseModel):
    keys: List[AccessKeyInfo]


class AccessKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    scopes: List[Scope] = Field(default_factory=lambda: [_READ])
    notebook_ids: Optional[List[str]] = Field(
        None, description="Limit the key to these notebooks; null for all you can reach"
    )
    expires_in_days: Optional[int] = Field(
        None, ge=1, le=3650, description="Days until the key stops working; null: never"
    )
    current_password: Optional[str] = Field(
        None, max_length=1024, description="Your password, asked again"
    )
    totp_code: Optional[str] = Field(
        None,
        max_length=20,
        description="An app code instead, for accounts without a password",
    )


class AccessKeyCreatedResponse(BaseModel):
    key: AccessKeyInfo
    token: str = Field(..., description="The access key. Shown once; store it now.")


# --- sharing --------------------------------------------------------------------


class NotebookShareEntry(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: ShareRole
    created: Optional[datetime] = None


class NotebookSharesResponse(BaseModel):
    owner: Optional[UserDirectoryEntry] = None
    your_role: NotebookRole
    shares: List[NotebookShareEntry]


class NotebookShareRequest(BaseModel):
    user_id: str
    role: ShareRole


class NotebookOwnerRequest(BaseModel):
    user_id: str


class ShareLinkInfo(BaseModel):
    id: str
    notebook_id: str
    kind: Literal["notebook", "artifact", "chat"]
    target_id: Optional[str] = None
    label: str = ""
    hint: str
    created: Optional[datetime] = None
    created_by: Optional[str] = None
    expires_at: Optional[datetime] = None
    last_used: Optional[datetime] = None
    views: int = 0
    expired: bool = False


class ShareLinkListResponse(BaseModel):
    links: List[ShareLinkInfo]


class ShareLinkCreateRequest(BaseModel):
    kind: Literal["notebook", "artifact", "chat"] = "notebook"
    target_id: Optional[str] = Field(
        None, description="The artifact or chat session for kind artifact or chat"
    )
    label: Optional[str] = Field(None, max_length=200)
    expires_in_days: Optional[int] = Field(None, ge=1, le=3650)


class ShareLinkCreatedResponse(BaseModel):
    link: ShareLinkInfo
    token: str = Field(..., description="Shown once")
    url_path: str = Field(
        ..., description="Path of the read-only page, e.g. /shared/<token>"
    )


class SharedNote(BaseModel):
    id: str
    title: Optional[str] = None
    content: Optional[str] = None
    updated: Optional[datetime] = None


class SharedSource(BaseModel):
    id: str
    title: Optional[str] = None
    url: Optional[str] = None
    kind: Optional[str] = None


class SharedArtifact(BaseModel):
    id: str
    title: Optional[str] = None
    type_name: Optional[str] = None
    format: Optional[str] = None
    renderer: Optional[str] = Field(
        None, description="The Studio renderer that displays it (as in the app)"
    )
    content: Optional[Any] = None
    created: Optional[datetime] = None


class SharedChatMessage(BaseModel):
    role: Literal["human", "ai"]
    content: str


class SharedView(BaseModel):
    """What a read-only share link shows. Never credentials or other notebooks."""

    kind: Literal["notebook", "artifact", "chat"]
    notebook_name: str
    notebook_description: Optional[str] = None
    label: str = ""
    notes: List[SharedNote] = Field(default_factory=list)
    sources: List[SharedSource] = Field(default_factory=list)
    artifacts: List[SharedArtifact] = Field(default_factory=list)
    chat_title: Optional[str] = None
    messages: List[SharedChatMessage] = Field(default_factory=list)
    expires_at: Optional[datetime] = None


# --- authenticator app -------------------------------------------------------------


class TotpSetupRequest(BaseModel):
    current_password: str = Field(..., max_length=1024)


class TotpSetupResponse(BaseModel):
    setup_token: str
    secret: str = Field(..., description="Base32 secret, for typing into the app")
    otpauth_uri: str
    qr_svg: str = Field(..., description="SVG of a QR code of otpauth_uri")


class TotpEnableRequest(BaseModel):
    setup_token: str = Field(..., max_length=200)
    code: str = Field(..., max_length=20)


class TotpEnabledResponse(BaseModel):
    recovery_codes: Optional[List[str]] = Field(
        None, description="Shown once, when this is the account's first second step"
    )
    session: Optional[LoginResponse] = None


class TotpSignInRequest(BaseModel):
    second_step_token: str = Field(..., max_length=200)
    code: str = Field(..., max_length=20)


# --- single sign-on -----------------------------------------------------------------


class OidcConfigResponse(BaseModel):
    configured: bool
    enabled: bool = False
    display_name: str = "Single sign-on"
    issuer: str = ""
    client_id: str = ""
    has_client_secret: bool = False
    allowed_domains: List[str] = Field(default_factory=list)
    allowed_emails: List[str] = Field(default_factory=list)
    auto_create: bool = False
    default_role: ShareRole = "viewer"
    redirect_path: str = Field(
        "/auth/oidc/callback",
        description="Register <the app's address> + this path at the provider",
    )


class OidcConfigRequest(BaseModel):
    enabled: bool = True
    display_name: Optional[str] = Field(None, max_length=60)
    issuer: str = Field(..., min_length=1, max_length=500)
    client_id: str = Field(..., min_length=1, max_length=500)
    client_secret: Optional[str] = Field(
        None, max_length=2000, description="Omit to keep the stored one"
    )
    allowed_domains: List[str] = Field(default_factory=list)
    allowed_emails: List[str] = Field(default_factory=list)
    auto_create: bool = False
    default_role: ShareRole = "viewer"
    current_password: Optional[str] = Field(None, max_length=1024)


class OidcStartResponse(BaseModel):
    authorization_url: str


class OidcCallbackRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=4096)
    state: str = Field(..., min_length=1, max_length=512)


# --- audit log ---------------------------------------------------------------------


class AuditEventEntry(BaseModel):
    id: str
    at: Optional[datetime] = None
    event: str
    outcome: str
    actor: Optional[str] = None
    actor_name: Optional[str] = None
    via: Optional[str] = None
    target: Optional[str] = None
    client: Optional[str] = None
    detail: Optional[Dict[str, Any]] = None


class AuditEventListResponse(BaseModel):
    events: List[AuditEventEntry]
    event_types: List[str]


class AuditSettingsResponse(BaseModel):
    retention_days: int


class AuditSettingsRequest(BaseModel):
    retention_days: int = Field(..., ge=7, le=3650)
