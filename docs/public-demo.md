# Hosting the demo UI as a public website

The Streamlit UI can run as a public demo that anyone can open from a link. Because a
public demo runs on your API key, `PUBLIC_DEMO=1` turns on these limits:

- **Models:** only the ones in `PUBLIC_DEMO_BACKENDS` (default: Gemini). Ollama can't run
  on a typical free host, and the side-by-side comparison is hidden because it doubles the
  cost of a run.
- **Sites:** only the pages on `PUBLIC_DEMO_HOSTS` (default: the four sample sites). Hosts
  must match exactly, and a page that redirects to another site is refused before the
  model sees it; `*` allows any public page.
- **Runs:** `PUBLIC_DEMO_SESSION_RUNS` per visit (default 10) and `PUBLIC_DEMO_DAILY_RUNS`
  for the whole site per day (default 200). A refused run never reaches the model.

Whatever the settings, the page browser can only reach public internet addresses. All of
its traffic goes through a small proxy inside the app that checks each destination before
connecting, so redirects, scripts and WebSockets can't reach a private network, and a
host name that changes what it resolves to (DNS rebinding) can't either. Pages get no
WebRTC, which could otherwise send packets on the local network. Plain `http://` pages
load a little slower through the proxy (one connection per request); `https://` pages
don't.

The counters live in memory, so a restart resets them, and reopening the page starts a new
visit. Treat them as a guard against accidents, and keep a hard spending limit with the
model provider too. Gemini's free tier needs no billing, and Google answers with a rate-limit
error when its free quota runs out; check the current quotas in Google AI Studio. Free-tier
prompts may be used by Google to improve its products, which is fine for public sample
pages.

## Hugging Face Spaces (free)

1. Create a Gemini API key at [aistudio.google.com](https://aistudio.google.com) (no billing
   needed for the free tier).
2. On [huggingface.co/new-space](https://huggingface.co/new-space), create a Space with the
   **Docker** SDK (blank template) and the free CPU hardware.
3. In the Space's **Settings → Variables and secrets**, add a **secret** named
   `GEMINI_API_KEY`.
4. Add the two files from [`deploy/huggingface/`](../deploy/huggingface) to the Space: the
   `Dockerfile` and the `README.md` (its header tells Spaces to use Docker on port 7860). You
   can upload them in the Space's **Files** tab, or push them with git.
5. The Space builds the app from this repository's `main` branch (change `REF` in the
   Dockerfile to pin a tag). The first build takes a few minutes. The app is then at
   `https://huggingface.co/spaces/<you>/<space-name>`.

To change a limit, add it as a Space **variable** (for example `PUBLIC_DEMO_DAILY_RUNS=50`);
the Space restarts with it. To pause the demo, use **Settings → Pause Space**.

Free Spaces sleep after a period without visitors and wake up on the next visit, which takes
about a minute.

## Trying public mode locally

```bash
PUBLIC_DEMO=1 PUBLIC_DEMO_BACKENDS=ollama streamlit run src/schema_extractor/ui.py
```

This shows the public layout and limits while running on your local model.
