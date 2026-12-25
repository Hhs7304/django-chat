"""Account signup and private, server-rendered chat views."""
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import llm
from .forms import MessageForm
from .models import ChatThread, Message

CONTEXT_MESSAGE_LIMIT = 20


@never_cache
@require_http_methods(["GET", "POST"])
def signup(request):
    """Create an account and start its authenticated session."""
    if request.user.is_authenticated:
        return redirect("chat:home")
    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("chat:home")
    return render(request, "registration/signup.html", {"form": form})


@never_cache
@login_required
@require_GET
def home(request):
    """Open the most recent private thread or show the first-chat screen."""
    threads = ChatThread.objects.filter(owner=request.user)
    recent = threads.first()
    if recent:
        return redirect("chat:thread", thread_id=recent.pk)
    return _workspace(request, threads)


@login_required
@require_POST
def new_thread(request):
    """Create a new thread for the signed-in account."""
    thread = ChatThread.objects.create(owner=request.user)
    return redirect("chat:thread", thread_id=thread.pk)


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def thread_detail(request, thread_id):
    """Read or append to a thread after verifying ownership."""
    threads = ChatThread.objects.filter(owner=request.user)
    thread = get_object_or_404(threads, pk=thread_id)
    form = MessageForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            _append_turn(thread, form.cleaned_data["message"])
        except llm.ProviderError as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("chat:thread", thread_id=thread.pk)
    return _workspace(request, threads, thread, form)


def _workspace(request, threads, thread=None, form=None):
    """Render the sidebar and transcript for the signed-in account."""
    return render(request, "chat/workspace.html", {
        "threads": threads,
        "thread": thread,
        "transcript": thread.messages.all() if thread else (),
        "form": form,
    })


def _append_turn(thread, prompt):
    """Generate the reply first, then save both messages in one transaction."""
    recent = list(thread.messages.order_by("-pk").values("role", "content")[
        :CONTEXT_MESSAGE_LIMIT
    ])
    context = list(reversed(recent))
    context.append({"role": Message.Role.USER, "content": prompt})
    reply = llm.generate_reply(context)
    title = " ".join(prompt.split())[:80] if thread.revision == 0 else thread.title

    with transaction.atomic():
        # Reject a reply generated from stale history if another send finished first.
        updated = ChatThread.objects.filter(pk=thread.pk, revision=thread.revision).update(
            title=title, updated_at=timezone.now(), revision=thread.revision + 1
        )
        if not updated:
            raise llm.ProviderError(
                "This chat changed while you were sending. Send your message again."
            )
        Message.objects.bulk_create([
            Message(thread=thread, role=Message.Role.USER, content=prompt),
            Message(thread=thread, role=Message.Role.ASSISTANT, content=reply),
        ])
