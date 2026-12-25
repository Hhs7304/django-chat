"""Forms for sending chat messages."""
from django import forms


class MessageForm(forms.Form):
    """Validate an individual prompt before calling the provider."""

    message = forms.CharField(
        label="Message",
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Write a message…"}),
    )
