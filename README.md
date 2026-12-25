# Threadline

Threadline is the first project from **AI internship Curriculum and Assignment (1) (1).xlsx**. The task in `GenAI!B15` requires a ChatGPT-like application with signup, login, chat thread history, and the ability to continue past chats. The workbook also lists the Google Python Style Guide, a Pylint score above 8, and Django tests in `GenAI!B29:B31`. [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html)

## Run on Windows

1. Extract the ZIP and open PowerShell in the extracted `django-chat` folder, where `manage.py` is located.
2. Run the following commands. Python 3.11.9 was used to verify the project. If `python` is unavailable and the Python launcher is installed, use `py -3` for the first command.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe manage.py migrate
   .\.venv\Scripts\python.exe manage.py runserver
   ```

3. Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Create an account, start a chat, and send a message. Start a second chat, then select the first one in the sidebar to continue it. Log out and back in to see the saved history.

The commands use the virtual environment's executable directly and work without changing PowerShell's script execution policy. Stop the server with Ctrl+C. Your data stays in `db.sqlite3` when you stop or restart Django.

## Enable AI replies

The app uses NVIDIA's hosted Chat Completions API by default with `meta/llama-3.3-70b-instruct`. Stop the server and set your key in the same PowerShell window using the masked prompt:

```powershell
$env:LLM_PROVIDER = "nvidia"
$env:NVIDIA_API_KEY = [System.Net.NetworkCredential]::new(
    "", (Read-Host "NVIDIA API key" -AsSecureString)
).Password
.\.venv\Scripts\python.exe manage.py runserver
```

The default API base is `https://integrate.api.nvidia.com/v1`. You can override `LLM_MODEL` to use another model available to your NVIDIA account. See the [NVIDIA API reference](https://docs.api.nvidia.com/nim/reference/meta-llama-3_3-70b-instruct-infer). `LLM_API_KEY` is also supported as a fallback when `NVIDIA_API_KEY` is unset. Other Chat Completions-compatible services can be configured using `LLM_PROVIDER`, `LLM_API_BASE`, `LLM_MODEL`, and `LLM_API_KEY`.

For NVIDIA, `NVIDIA_API_KEY` takes priority over `LLM_API_KEY`. Set the variable in the same terminal where you start Django. An already running server will not receive variables set afterward or in another terminal: stop it with Ctrl+C and start it again. Provider failures print a safe diagnostic in the server terminal without exposing your key or upstream response body.

The key stays in the server process environment. The provider receives your prompt and up to 20 prior messages from the selected chat. This integration generates answers through the hosted model; it does not perform live web searches.

If credentials are missing or rejected, the request times out, or the provider returns an invalid or empty answer, the app saves this ordinary reply with your prompt: "I'm unable to answer right now. Please try again shortly." It does not echo prompts or display demo replies. Existing saved transcripts remain unchanged. Clear the key with `Remove-Item Env:NVIDIA_API_KEY` or close PowerShell.

## Run the checks

From the project folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe -m pylint --fail-under=8.01 manage.py config chat
```

The tests cover signup, login, logout, request forgery protection, multiple threads, saved history, follow-up context, ownership checks, draft retention, concurrent sends, HTML escaping, and the provider HTTP contract. Tests use fake provider responses and do not need an API key.

## How a message moves through Django

| File | What it does |
| --- | --- |
| `manage.py`, `config/settings.py` | Load Django settings and configure SQLite, authentication, and provider settings. |
| `config/urls.py`, `chat/urls.py` | Route browser requests to account and chat views. |
| `chat/models.py`, `chat/migrations/` | Store threads and messages. Each thread belongs to one account, and each message belongs to one thread. The migration creates those tables. |
| `chat/forms.py`, `chat/views.py` | Validate each prompt, enforce ownership, build the context, and save the exchange. |
| `chat/llm.py` | Send a server-side request to the configured AI provider, with a generic fallback on failure. |
| `templates/`, `chat/static/chat/` | Render the account and chat pages, style them, and show a waiting state while a message is sent. |
| `chat/tests.py` | Check the public routes and provider behavior using Django's test runner. |

For a follow-up, the browser submits a form to the selected thread's URL. The view looks up the thread using both the URL ID and the signed-in user. It validates the prompt, reads the recent messages in order, and calls the provider. After a successful reply, a database transaction records both messages and updates the thread. A revision check prevents saving a reply generated from stale context if two sends overlap. The browser then loads the updated transcript with a GET request.

## Implementation choices

SQLite and server-rendered Django templates are the requested lightweight stack. Logout uses Django's built-in session authentication. Automatic titles from the first prompt, recent-first sorting, an API context limit of 20 stored messages, plain-text rendering, and one complete reply per send are choices for this implementation. AI replies use NVIDIA by default, with a generic fallback when the provider is unavailable.

The included settings and Django development server are intended for a local run. The project ZIP contains source and migrations. Running `migrate` creates your own database.
