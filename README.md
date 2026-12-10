# Learn2Earn Agreement Assistant

Ask about the Learner Enrolment Agreement, Existing Learner Addendum, and Summary of Terms. Open any citation to read the matched excerpt or jump to the corresponding PDF page. The existing learner checklist highlights important clauses from all three documents. The balance estimator combines monthly modular support times months received with the stipend estimated from your cohort, less any months you weren't paid, then applies 2× before payments, credits or waivers. Direct NJFP payments count as ₦0; the March option assumes March 2026 as the first paid month.

## Run locally

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8080
```

Open [localhost:8080](http://localhost:8080). For generated answers, supply `GEMINI_API_KEY` in the server environment. The default model is `gemini-3.5-flash-lite`; change it with `GEMINI_MODEL` if needed. Without a key, or if Gemini is unavailable or produces an unusable response, the app returns searchable excerpts instead.

## Deploy to Render's free tier

1. Push this repository to GitHub and create a **Blueprint** in Render from that repo. The checked-in `render.yaml` declares a free Docker service and its health check.
2. Set `GEMINI_API_KEY` in the Blueprint setup if you want generation. To deploy without a key, skip that secret or create a free **Docker Web Service** from the same repository and leave the variable unset.
3. After the deploy, open the Render service URL and ask a question. Free instances can take time to wake after inactivity.

The same `Dockerfile` works locally with `docker build -t learn2earn .` and `docker run --rm -p 8080:8080 learn2earn`. Set the container environment from a secure source to enable generation. The server serves the API and static UI on the same port and honors `PORT`.

## How answers work

At startup, pypdf extracts the text of the 73 original PDF pages. The server ranks overlapping, page-scoped passages using BM25, then optionally sends the question and top matches to Gemini. It returns only valid numbered citations as links to PDF page numbers, including the cover page. The app does not keep a persistent chat history. Do not enter personal information; when generation is on, questions and retrieved excerpts are sent to Gemini.

The app applies the requester-supplied rule that the starting repayment balance is **2× support actually received**, including Legacy Cash Stipend payments, before credits, waivers, and repayments. The PDFs say that stipend payments count toward the balance but do not explicitly set their multiplier. The app marks the distinction; it is not a substitute for the executed agreement or legal advice.

Question submissions are limited to two per client IP per day and reset at midnight Lagos time. Set the positive integer `DAILY_QUESTION_LIMIT` to change the limit. The quota is held in memory by the server process, so a restart resets it; people sharing an IP share the quota. The estimator has no question limit.

Set `TRUSTED_PROXY_HOPS` to the number of trusted proxies appending addresses to `X-Forwarded-For`. The default is `1` for Render; use `0` when serving directly without a trusted proxy.

Gemini answers and document abstentions are cached in memory by normalized question and document filter. The cache keeps the 256 most recently used answers by default; set `ANSWER_CACHE_SIZE` to change its capacity or use `0` to disable it. Extractive fallbacks aren’t cached. Cache hits still count toward the question limit.

## Tests

```sh
pip install -r requirements-dev.txt
python -m pytest
```
