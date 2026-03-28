"""
core_server URL Configuration

将所有 /api/ 前缀的请求路由到 chat_api 应用处理。
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns: list = [
    path("admin/", admin.site.urls),
    path("api/", include("chat_api.urls")),
]
