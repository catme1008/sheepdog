"""Root URL configuration."""

from pathlib import Path

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import FileResponse, Http404, HttpResponseNotFound
from django.urls import include, path, re_path
from django.views.decorators.cache import never_cache
from django.views.static import serve as static_serve


def _frontend_dist() -> Path:
    return Path(settings.ROOT_DIR) / "frontend" / "dist"


@never_cache
def spa_index(_request):
    index = _frontend_dist() / "index.html"
    if not index.exists():
        raise Http404("前端尚未构建。请先运行: cd frontend && npm run build")
    return FileResponse(index.open("rb"), content_type="text/html")


def frontend_asset(request, path: str):
    dist = _frontend_dist()
    if not dist.exists():
        return HttpResponseNotFound("frontend dist missing")
    return static_serve(request, path, document_root=str(dist))


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/chat/", include("chat.urls")),
    path("api/desktop/", include("desktop.urls")),
    re_path(r"^(?P<path>(?:assets|icons\.svg|favicon\.svg|favicon\.ico).*)$", frontend_asset),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

urlpatterns += [
    re_path(r"^(?!api/|admin/|static/|media/|ws/).*$", spa_index),
]
