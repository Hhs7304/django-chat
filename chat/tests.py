"""Regression tests for private chats and the AI provider adapter."""
import json
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from . import llm
from .models import ChatThread, Message


class AccountTests(TestCase):
    """Exercise Django authentication through the public forms."""

    def test_signup_logout_and_login(self):
        """A new account can sign out and return with its password."""
        passwords = {"password1": "training-pass-23!", "password2": "training-pass-23!"}
        response = self.client.post(reverse("signup"), {"username": "learner", **passwords})
        self.assertRedirects(response, reverse("chat:home"))
        self.assertEqual(self.client.session["_auth_user_id"], str(
            get_user_model().objects.get(username="learner").pk
        ))
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            reverse("login"), {"username": "learner", "password": passwords["password1"]}
        )
        self.assertRedirects(response, reverse("chat:home"))

    def test_signed_out_users_are_redirected(self):
        """Anonymous requests cannot read or create threads."""
        for url in (reverse("chat:home"), reverse("chat:thread", args=[1])):
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        response = self.client.post(reverse("chat:new_thread"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ChatThread.objects.count(), 0)

    def test_chat_changes_require_csrf_token(self):
        """A signed-in session alone is insufficient to submit a form."""
        user = get_user_model().objects.create_user(username="learner")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        thread = ChatThread.objects.create(owner=user)
        self.assertEqual(client.post(reverse("chat:new_thread")).status_code, 403)
        url = reverse("chat:thread", args=[thread.pk])
        self.assertEqual(client.post(url, {"message": "Hello"}).status_code, 403)
        self.assertFalse(thread.messages.exists())


class ChatTests(TestCase):
    """Exercise persistence, continuation, and account isolation."""

    @classmethod
    def setUpTestData(cls):
        """Create two accounts and one saved thread per account."""
        cls.alice = get_user_model().objects.create_user(username="alice")
        bob = get_user_model().objects.create_user(username="bob")
        cls.thread = ChatThread.objects.create(owner=cls.alice)
        cls.other = ChatThread.objects.create(owner=bob, title="Bob's private thread")
        Message.objects.create(thread=cls.other, role=Message.Role.USER, content="Private prompt")

    def setUp(self):
        self.client.force_login(self.alice)
        self.url = reverse("chat:thread", args=[self.thread.pk])

    def test_creates_multiple_private_threads(self):
        """New chats get their own durable thread rows."""
        endpoint = reverse("chat:new_thread")
        self.assertEqual(self.client.get(endpoint).status_code, 405)
        response = self.client.post(endpoint)
        created = ChatThread.objects.filter(owner=self.alice).first()
        self.assertRedirects(response, reverse("chat:thread", args=[created.pk]))
        self.assertEqual(ChatThread.objects.filter(owner=self.alice).count(), 2)

    @patch("chat.views.llm.generate_reply", side_effect=["First answer", "Second answer"])
    def test_reopens_thread_and_continues_with_history(self, generate):
        """After signing back in, a follow-up includes the prior conversation."""
        self.assertRedirects(self.client.post(self.url, {"message": "First prompt"}), self.url)
        self.client.logout()
        self.client.force_login(self.alice)
        self.assertContains(self.client.get(self.url), "First answer")
        self.assertRedirects(self.client.post(self.url, {"message": "Follow-up"}), self.url)
        generate.assert_called_with([
            {"role": "user", "content": "First prompt"},
            {"role": "assistant", "content": "First answer"},
            {"role": "user", "content": "Follow-up"},
        ])
        self.assertEqual(list(self.thread.messages.values_list("content", flat=True)), [
            "First prompt", "First answer", "Follow-up", "Second answer",
        ])
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.title, "First prompt")

    @patch("chat.views.llm.generate_reply")
    def test_other_account_cannot_list_read_or_post(self, generate):
        """Ownership is enforced in the sidebar and on direct URLs."""
        other_url = reverse("chat:thread", args=[self.other.pk])
        self.assertNotContains(self.client.get(self.url), "private thread")
        self.assertEqual(self.client.get(other_url).status_code, 404)
        self.assertEqual(self.client.post(other_url, {"message": "Intrusion"}).status_code, 404)
        self.assertEqual(self.other.messages.count(), 1)
        generate.assert_not_called()

    @patch("chat.views.llm.generate_reply")
    def test_invalid_prompts_do_not_contact_provider(self, generate):
        """Whitespace and overlong input fail form validation."""
        for prompt in ("   ", "A" * 4001):
            response = self.client.post(self.url, {"message": prompt})
            self.assertTrue(response.context["form"].errors)
        generate.assert_not_called()
        self.assertFalse(self.thread.messages.exists())

    @patch("chat.views.llm.generate_reply", side_effect=llm.ProviderError("Provider unavailable."))
    def test_provider_failure_retains_prompt_without_partial_history(self, _generate):
        """An error can be retried with the same draft."""
        response = self.client.post(self.url, {"message": "Retry this"})
        self.assertContains(response, "Provider unavailable.")
        self.assertContains(response, "Retry this")
        self.assertFalse(self.thread.messages.exists())
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.title, "New chat")

    @patch("chat.views.llm.generate_reply", return_value="<strong>hello</strong>")
    def test_transcript_escapes_html(self, _generate):
        """User and assistant text are rendered without interpretation as HTML."""
        prompt = "<strong>hello</strong>"
        response = self.client.post(self.url, {"message": prompt}, follow=True)
        self.assertNotContains(response, "Demo mode")
        self.assertNotContains(response, prompt)
        self.assertContains(response, "&lt;strong&gt;hello&lt;/strong&gt;")

    @patch("chat.views.llm.generate_reply", return_value="A new answer")
    def test_stale_revision_does_not_append_a_reply(self, generate):
        """A concurrent change cannot silently save a reply to stale history."""

        def concurrent_update(_messages):
            ChatThread.objects.filter(pk=self.thread.pk).update(revision=1)
            return "Stale answer"

        generate.side_effect = concurrent_update
        response = self.client.post(self.url, {"message": "A racing prompt"})
        self.assertContains(response, "This chat changed while you were sending.")
        self.assertFalse(self.thread.messages.exists())


@override_settings(
    LLM_PROVIDER="openai-compatible",
    LLM_API_BASE="https://provider.example/v1/",
    LLM_API_KEY="test-key",
    LLM_MODEL="test-model",
)
class ProviderTests(SimpleTestCase):
    """Verify the HTTP contract with deterministic fake replies."""

    @patch("chat.llm.build_opener")
    def test_posts_chat_completions_request_and_reads_reply(self, opener):
        """The adapter sends the model, bearer key, and ordered messages."""
        response = b'{"choices":[{"message":{"content":" A reply "}}]}'
        http_open = opener.return_value.open
        http_open.return_value = BytesIO(response)
        messages = [{"role": "user", "content": "Hello"}]
        self.assertEqual(llm.generate_reply(messages), "A reply")
        request = http_open.call_args.args[0]
        self.assertEqual(request.full_url, "https://provider.example/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(json.loads(request.data), {
            "model": "test-model", "messages": messages, "stream": False,
        })

    @patch("chat.llm.build_opener")
    def test_quota_error_uses_safe_message(self, opener):
        """Upstream diagnostics stay out of the user-facing exception."""
        opener.return_value.open.side_effect = HTTPError(
            "https://provider.example/v1/chat/completions",
            429, "secret upstream details", {}, BytesIO(b"secret upstream details"),
        )
        self.assertEqual(llm.generate_reply([{"role": "user", "content": "Hello"}]),
                         llm.FALLBACK_REPLY)

    @patch("chat.llm.build_opener")
    def test_malformed_replies_are_handled(self, opener):
        """Malformed provider payloads become a retryable error."""
        opener.return_value.open.return_value = BytesIO(b'{"choices": []}')
        self.assertEqual(llm.generate_reply([{"role": "user", "content": "Hello"}]),
                         llm.FALLBACK_REPLY)

    @override_settings(LLM_API_KEY="")
    @patch("chat.llm.build_opener")
    def test_hosted_provider_requires_key(self, opener):
        """Missing credentials are reported before making an HTTP request."""
        self.assertEqual(llm.generate_reply([{"role": "user", "content": "Hello"}]),
                         llm.FALLBACK_REPLY)
        opener.assert_not_called()

    @override_settings(LLM_PROVIDER="nvidia",
                       LLM_API_BASE="https://integrate.api.nvidia.com/v1",
                       LLM_MODEL="meta/llama-3.3-70b-instruct")
    @patch("chat.llm.build_opener")
    def test_nvidia_request_and_failure_cases(self, opener):
        """NVIDIA replies pass through; credential and network failures fall back."""
        http_open = opener.return_value.open
        messages = [{"role": "user", "content": "Hello"}]
        http_open.return_value = BytesIO(b'{"choices":[{"message":{"content":"Hello!"}}]}')
        self.assertEqual(llm.generate_reply(messages), "Hello!")
        request = http_open.call_args.args[0]
        self.assertEqual(request.full_url,
                         "https://integrate.api.nvidia.com/v1/chat/completions")
        self.assertEqual(json.loads(request.data)["model"], "meta/llama-3.3-70b-instruct")
        for code in (401, 403, 429, 500):
            with self.subTest(code=code):
                http_open.side_effect = HTTPError(request.full_url, code, "private", {},
                                                 BytesIO(b"private"))
                self.assertEqual(llm.generate_reply(messages), llm.FALLBACK_REPLY)
        http_open.side_effect = TimeoutError("private")
        self.assertEqual(llm.generate_reply(messages), llm.FALLBACK_REPLY)
        http_open.side_effect = None
        for body in (b'{}', b'not json', b'{"choices":[{"message":{"content":" "}}]}'):
            with self.subTest(body=body):
                http_open.return_value = BytesIO(body)
                self.assertEqual(llm.generate_reply(messages), llm.FALLBACK_REPLY)

    @override_settings(LLM_PROVIDER="demo")
    def test_old_demo_setting_never_echoes_prompt(self):
        """An obsolete configuration returns the same ordinary fallback."""
        self.assertEqual(llm.generate_reply([{"role": "user", "content": "Hello"}]),
                         llm.FALLBACK_REPLY)
