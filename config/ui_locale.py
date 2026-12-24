"""UI language preference (English / Arabic) for chrome, logos, and document dir."""

from urllib.parse import urlsplit

from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from config.http import safe_redirect_path
from config.ui_strings import UI_JS_KEYS, UiText, catalog_json

SESSION_KEY = "ui_language"
COOKIE_NAME = "ui_language"
COOKIE_MAX_AGE = 365 * 24 * 60 * 60
DEFAULT = "en"

LANGUAGES = {
    "en": {"dir": "ltr", "label": "English", "short": "EN"},
    "ar": {"dir": "rtl", "label": "العربية", "short": "عربي"},
}


def normalize(value: str | None) -> str:
    code = (value or "").strip().lower()
    return code if code in LANGUAGES else DEFAULT


def resolve(request) -> str:
    session_lang = request.session.get(SESSION_KEY)
    if session_lang in LANGUAGES:
        return session_lang
    cookie_lang = request.COOKIES.get(COOKIE_NAME)
    if cookie_lang in LANGUAGES:
        return cookie_lang
    return DEFAULT


def bind(request, language: str) -> str:
    language = normalize(language)
    request.ui_language = language
    request.ui_dir = LANGUAGES[language]["dir"]
    return language


class UiLocaleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        bind(request, resolve(request))
        return self.get_response(request)


def ui_locale(request):
    language = getattr(request, "ui_language", None) or resolve(request)
    return {
        "ui_language": language,
        "ui_dir": LANGUAGES[language]["dir"],
        "ui": UiText(language),
        "ui_i18n_json": catalog_json(language, UI_JS_KEYS),
        "ui_languages": [
            {
                "code": code,
                "label": meta["label"],
                "short": meta["short"],
                "active": code == language,
            }
            for code, meta in LANGUAGES.items()
        ],
    }


def _return_url(request) -> str:
    """The page to go back to: the submitted ``next``, else the referring page."""
    candidate = safe_redirect_path(request, request.POST.get("next") or request.GET.get("next"))
    if not candidate:
        referer = urlsplit(safe_redirect_path(request, request.META.get("HTTP_REFERER")))
        candidate = referer.path + (f"?{referer.query}" if referer.query else "")
    if not candidate or candidate.startswith(reverse("set_ui_language")):
        return "/"
    return candidate


@require_http_methods(["GET", "POST"])
def set_ui_language(request):
    language = bind(
        request,
        request.POST.get("language") or request.GET.get("language"),
    )
    request.session[SESSION_KEY] = language
    response = redirect(_return_url(request))
    response.set_cookie(
        COOKIE_NAME,
        language,
        max_age=COOKIE_MAX_AGE,
        samesite="Lax",
        secure=request.is_secure(),
    )
    return response
