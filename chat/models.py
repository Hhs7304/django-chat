"""A private chat thread and its ordered messages."""
from django.conf import settings
from django.db import models


class ChatThread(models.Model):
    """A conversation owned by one Django user."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_threads"
    )
    title = models.CharField(max_length=80, default="New chat")
    updated_at = models.DateTimeField(auto_now=True)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        """Display recently active conversations first."""

        ordering = ["-updated_at", "-pk"]

    def __str__(self):
        return self.title


class Message(models.Model):
    """One user or assistant entry in a conversation."""

    class Role(models.TextChoices):
        """Roles accepted by the text completion API."""

        USER = "user", "You"
        ASSISTANT = "assistant", "Assistant"

    thread = models.ForeignKey(ChatThread, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=9, choices=Role.choices)
    content = models.TextField()

    class Meta:
        """Use insert order as the transcript order."""

        ordering = ["pk"]
        indexes = [models.Index(fields=["thread", "id"], name="message_thread_order")]

    def __str__(self):
        return f"{self.get_role_display()} in chat {self.thread_id}"
