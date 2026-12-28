"""The project's admin site: the app's sign-in, and the own-password form through a service.

Django's AdminSite.login checks a password alone. Since #176 every sign-in needs a second
factor (ADR 0009), so the admin has no login form of its own: a visitor who is not signed in
as staff is sent to the app's sign-in (/login), the same two steps with the same login limits,
and opens the admin again once signed in. A POST with a password to the old form gets the same
redirect and is never checked, so the admin is no way to guess passwords either. A signed-in
session without a second factor never reaches this view: SecondFactorMiddleware ends it.

The site's own password change view ("Change password" in the header) saves
through user_set_password, like UserAdmin's form for other users. Like that form it needs a
second factor of the last MFA_STEP_UP_SECONDS (#518): without one it comes back with a link to
the Security page of the account, and nothing is saved.
"""

from typing import Any

from django.contrib import admin
from django.contrib.admin.forms import AdminPasswordChangeForm
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from cultures.audit.context import audit_context
from cultures.audit.models import Channel

from . import services, signin
from .models import User

# The app's sign-in page (the frontend route): the password step, then the second factor.
APP_SIGN_IN = "/login"
# The app's page where a signed-in person confirms their second factor again (the step-up).
STEP_UP_PAGE = "/account/security"


def step_up_message() -> SafeString:
    """Why a change of privileges or a password was refused, with the link to the step-up (#518)."""
    return format_html(
        "Changing privileges or a password asks your second factor again. Confirm it on"
        ' <a href="{}">the Security page of your account</a>, then save again here.',
        STEP_UP_PAGE,
    )


def step_up_refused(request: HttpRequest, context: dict[str, Any]) -> TemplateResponse:
    """The answer to a password form sent without a fresh second factor (#518): the reason with
    the link to the step-up and a way back to the form, 403, nothing saved."""
    return TemplateResponse(
        request,
        "admin/users/step_up_required.html",
        {
            **context,
            "title": "Confirm your second factor",
            "refusal": step_up_message(),
            "back": request.get_full_path(),
        },
        status=403,
    )


def staff_actor(request: HttpRequest) -> User | None:
    """The signed-in user as the audit actor of an admin write."""
    return request.user if isinstance(request.user, User) else None


class OwnPasswordChangeForm(AdminPasswordChangeForm):
    def save(self, commit: bool = True) -> User:
        if not commit:
            raise ValueError("a password is only saved through user_set_password")
        password: str = self.cleaned_data["new_password1"]
        # PasswordChangeView then updates the session hash from form.user: the saved one.
        saved = services.user_set_password(user=self.user, raw_password=password)
        self.user = saved
        return saved


class AdminSite(admin.AdminSite):
    password_change_form = OwnPasswordChangeForm

    def login(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        if isinstance(request.user, User) and request.user.is_active and request.user.is_staff:
            return super().login(request, extra_context)  # Django sends them to the index
        return HttpResponseRedirect(APP_SIGN_IN)

    def logout(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> TemplateResponse:
        """Django's LogoutView signs out on POST, after the CSRF check of admin_view. The
        sign-out is recorded first, like the API's (#461)."""
        if request.method == "POST":
            signin.sign_out(request, Channel.WEB)
        return super().logout(request, extra_context)

    def password_change(
        self, request: HttpRequest, extra_context: dict[str, Any] | None = None
    ) -> TemplateResponse:
        if request.method == "POST" and not signin.fresh(request):
            return step_up_refused(request, self.each_context(request))
        with audit_context(channel=Channel.WEB, actor=staff_actor(request)):
            return super().password_change(request, extra_context)
