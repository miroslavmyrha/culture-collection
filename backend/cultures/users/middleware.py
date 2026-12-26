from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from cultures.audit.models import Channel

from .signin import NO_SECOND_FACTOR, end_session, is_verified


class SecondFactorMiddleware:
    """Ends a signed-in session that has no second factor (ADR 0009, #176).

    cultures.users.signin marks a session when a second factor signs it in. A session signed
    in any other way, one from before #176 included, is signed out here before any view runs,
    in the API and in the admin alike. Right after AuthenticationMiddleware. Each such end is
    a user_session_ended event (#461).
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response
        self.admin = "/" + settings.ADMIN_PATH.lstrip("/")

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if getattr(request.user, "is_authenticated", False) and not is_verified(request):
            channel = Channel.WEB if request.path.startswith(self.admin) else Channel.API
            end_session(request, channel, NO_SECOND_FACTOR)
        return self.get_response(request)
