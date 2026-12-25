"""Chat workspace routes."""
from django.urls import path

from . import views

app_name = "chat"  # pylint: disable=invalid-name
urlpatterns = [
    path("", views.home, name="home"),
    path("chats/new/", views.new_thread, name="new_thread"),
    path("chats/<int:thread_id>/", views.thread_detail, name="thread"),
]
