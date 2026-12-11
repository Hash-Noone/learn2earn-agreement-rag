from datetime import datetime, timedelta, timezone
from pathlib import Path
from shutil import which
from subprocess import run

import httpx
import pytest
from fastapi.testclient import TestClient

from app import AnswerCache, app
from retrieval import Index, chunk_page


@pytest.fixture(scope="module")
def index():
    return Index(Path(__file__).resolve().parents[1] / "data")


@pytest.fixture
def client(monkeypatch, request):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("DAILY_QUESTION_LIMIT", raising=False)
    monkeypatch.delenv("ANSWER_CACHE_SIZE", raising=False)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    monkeypatch.delenv("CLIENT_IP_HEADERS", raising=False)
    if hasattr(request, "param"):
        monkeypatch.setenv("CLIENT_IP_HEADERS", request.param)
    with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
        yield test_client


@pytest.mark.parametrize("client", [""], indirect=True)
def test_daily_question_quota_is_per_ip_and_resets_at_midnight_lagos(client, monkeypatch):
    now = datetime(2026, 12, 10, 22, 59, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(app.state.question_quota, "clock", lambda: now)
    ip = {"X-Forwarded-For": "203.0.113.7, 192.0.2.1", "CF-Connecting-IP": "203.0.113.7"}
    question = {"question": "When does the stipend end?"}
    status = client.get("/api/ask/quota", headers=ip)
    assert status.status_code == 204
    assert status.headers["X-Question-Limit"] == "2"
    assert status.headers["X-Questions-Remaining"] == "2"
    for invalid in ("   ", "x" * 601):
        assert client.post("/api/ask", headers=ip, json={"question": invalid}).status_code == 422
    for remaining in ("1", "0"):
        accepted = client.post("/api/ask", headers=ip, json=question)
        assert accepted.status_code == 200
        assert accepted.headers["X-Questions-Remaining"] == remaining
    rejected = client.post(
        "/api/ask",
        headers={"X-Forwarded-For": "203.0.113.8, 192.0.2.1", "CF-Connecting-IP": "203.0.113.8"},
        json=question,
    )
    assert rejected.status_code == 429
    assert rejected.headers["Retry-After"] == "1"
    assert rejected.headers["X-Questions-Remaining"] == "0"
    assert "midnight Lagos time" in rejected.json()["detail"]
    other = client.post(
        "/api/ask", headers={"X-Forwarded-For": "203.0.113.7, 192.0.2.2"}, json=question
    )
    assert other.status_code == 200
    assert other.headers["X-Questions-Remaining"] == "1"
    assert client.get("/api/ask/quota").headers["X-Questions-Remaining"] == "2"
    now += timedelta(seconds=1)
    assert client.get("/api/ask/quota", headers=ip).headers["X-Questions-Remaining"] == "2"
    assert client.post("/api/ask", headers=ip, json=question).headers["X-Questions-Remaining"] == "1"


@pytest.mark.parametrize("client", ["cf-connecting-ip"], indirect=True)
def test_render_visitor_ips_have_separate_quotas_behind_the_same_proxy(client):
    first = {
        "CF-Connecting-IP": "203.0.113.7", "True-Client-IP": "192.0.2.4",
        "X-Forwarded-For": "192.0.2.1",
    }
    second = {**first, "CF-Connecting-IP": "203.0.113.8"}
    question = {"question": "When does the stipend end?"}
    assert client.post("/api/ask", headers=first, json=question).headers["X-Questions-Remaining"] == "1"
    assert client.get("/api/ask/quota", headers=second).headers["X-Questions-Remaining"] == "2"
    assert client.post("/api/ask", headers=second, json=question).headers["X-Questions-Remaining"] == "1"
    assert client.post("/api/ask", headers=first, json=question).headers["X-Questions-Remaining"] == "0"
    assert client.post("/api/ask", headers=first, json=question).status_code == 429
    assert client.get("/api/ask/quota", headers=second).headers["X-Questions-Remaining"] == "1"


@pytest.mark.parametrize("client", ["cf-connecting-ip,true-client-ip"], indirect=True)
@pytest.mark.parametrize(
    ("headers", "fallback"),
    [
        ({"CF-Connecting-IP": "invalid", "True-Client-IP": "2001:db8::1", "X-Forwarded-For": "192.0.2.1"},
         {"True-Client-IP": "2001:0db8::1"}),
        ({"CF-Connecting-IP": "invalid", "True-Client-IP": "not an IP", "X-Forwarded-For": "192.0.2.1"},
         {"X-Forwarded-For": "192.0.2.1"}),
        ({"CF-Connecting-IP": "192.0.2.1, 192.0.2.2", "X-Forwarded-For": "invalid"}, {}),
    ],
)
def test_invalid_visitor_ip_headers_fall_back_in_order(client, headers, fallback):
    question = {"question": "When does the stipend end?"}
    assert client.post("/api/ask", headers=headers, json=question).status_code == 200
    assert client.get("/api/ask/quota", headers=fallback).headers["X-Questions-Remaining"] == "1"


def test_default_quota_ignores_unconfigured_visitor_ip_headers(client):
    question = {"question": "When does the stipend end?"}
    for octet, expected in ((7, "1"), (8, "0")):
        headers = {"CF-Connecting-IP": f"203.0.113.{octet}", "True-Client-IP": f"192.0.2.{octet}"}
        response = client.post("/api/ask", headers=headers, json=question)
        assert response.status_code == 200
        assert response.headers["X-Questions-Remaining"] == expected
    assert client.post(
        "/api/ask",
        headers={"CF-Connecting-IP": "203.0.113.9", "True-Client-IP": "192.0.2.9"},
        json=question,
    ).status_code == 429


def test_question_quota_falls_back_to_peer_when_proxy_chain_is_short(client, monkeypatch):
    monkeypatch.setattr(app.state, "trusted_proxy_hops", 2)
    question = {"question": "When does the stipend end?"}
    for header in ({}, {"X-Forwarded-For": "203.0.113.7"}):
        assert client.post("/api/ask", headers=header, json=question).status_code == 200
    assert client.post("/api/ask", json=question).status_code == 429
    two_hops = {"X-Forwarded-For": "203.0.113.7, 192.0.2.1"}
    assert client.post("/api/ask", headers=two_hops, json=question).status_code == 200
    same_client = {"X-Forwarded-For": "203.0.113.7, 192.0.2.2"}
    assert client.get("/api/ask/quota", headers=same_client).headers["X-Questions-Remaining"] == "1"


def test_chunks_overlap_and_keep_every_word():
    assert chunk_page("  one two\nthree four five six ", size=4, overlap=2) == [
        "one two three four",
        "three four five six",
    ]
    assert chunk_page("  ") == []


def test_retrieval_covers_every_pdf_page_and_filters(index):
    assert index.pages == {"agreement": 61, "addendum": 6, "summary": 6}
    assert len({(p.document.id, p.page) for p in index.passages}) == 73
    question = "When does the Legacy Cash Stipend end?"
    matches = index.search(question, document="addendum")
    assert all(p.document.id == "addendum" for p in matches)
    assert any(p.page == 3 and "February 1, 2027" in p.text for p in matches[:4])
    assert index.search("xyzzynonexistent") == []


@pytest.mark.parametrize("question", ["Can I work while studying?", "Can I have a job while in university?"])
def test_work_and_study_queries_retrieve_the_external_commitment_clause(index, question):
    matches = index.search(question, limit=4)
    assert any(
        passage.document.id == "agreement"
        and passage.page == 8
        and "Learner Support shall only be available to a Learner who has no commitment other than the Programme"
        in passage.text
        and "any employment, engagement or other work (whether paid or unpaid)" in passage.text
        for passage in matches
    )


def test_repayment_start_query_retrieves_default_installment_date(index):
    matches = index.search("When does repayment start if I leave or find paid work?", limit=4)
    assert any(
        passage.document.id == "agreement"
        and "3.4.3" in passage.text
        and "equal monthly instalments" in passage.text
        and "first day of the month following the expiry" in passage.text
        for passage in matches
    )


@pytest.mark.parametrize("term", ["work-placement", "work‑placement"])
def test_hyphenated_work_placement_retrieves_six_month_commitment(index, term):
    matches = index.search(f"Will Learn2Earn find me a {term}?", limit=4)
    assert matches == index.search("Will Learn2Earn find me a work placement?", limit=4)
    assert any(
        passage.document.id == "agreement"
        and "2.24.3.2 Subject to" in passage.text
        and "suitable paid Work Placement" in passage.text
        and "within six (6) months" in passage.text
        for passage in matches
    )


def test_addendum_eligibility_context_includes_execution_and_approval(index):
    matches = index.search(
        "Who qualifies for the Existing Learner Addendum? Is starting on December 1, 2026 sufficient on its own?"
    )
    assert any(
        passage.document.id == "addendum"
        and "1.1 This Addendum" in passage.text
        and "executes this Addendum" in passage.text
        and "1.3 Satisfaction" in passage.text
        and "written approval" in passage.text
        for passage in matches
    )


@pytest.mark.parametrize(
    "question",
    ["How long can I collect modular support?", "For how many months is modular learner support available?"],
)
def test_modular_support_duration_retrieves_the_approved_period_and_cohort_rules(index, question):
    matches = index.search(question, limit=4)
    summary = " ".join(p.text for p in matches if p.document.id == "summary" and p.page == 2)
    agreement = " ".join(p.text for p in matches if p.document.id == "agreement" and p.page == 48)
    addendum = " ".join(p.text for p in matches if p.document.id == "addendum" and p.page == 4)
    assert "does not specify a universal end date" in summary
    assert "SUPPORT PERIOD (one- time, monthly or annually)" in agreement
    assert "support items and periods approved and recorded in Schedule 3" in addendum
    assert "shall cease to be entitled" in addendum
    assert "may transition from the Legacy Cash Stipend to modular" in addendum


def test_estimator_counts_one_month_of_modular_support_when_months_are_blank():
    node = which("node")
    if not node:
        pytest.skip("Node.js is required to run the estimator script")
    script = r"""
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const vm = require('node:vm');
    const fields = new Map();
    const field = (id) => {
      if (!fields.has(id)) {
        fields.set(id, {value: '', validity: {valid: true}, querySelectorAll: () => [], addEventListener() {}});
      }
      return fields.get(id);
    };
    const context = {document: {querySelector: field}, fetch: () => new Promise(() => {})};
    vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), context);
    field('#modular-support').value = '25000.50';
    context.updateEstimate();
    assert.equal(field('#estimate').value, '₦50,001');
    assert.match(field('#estimate-breakdown').textContent, /₦25,000\.5 \(1 month\)/);
    field('#modular-months').value = '0';
    context.updateEstimate();
    assert.equal(field('#estimate').value, '₦0');
    """
    result = run(
        [node, "-e", script, str(Path(__file__).resolve().parents[1] / "static" / "chat.js")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_chat_history_restores_latest_exchanges_and_citations():
    node = which("node")
    if not node:
        pytest.skip("Node.js is required to run the chat script")
    script = """
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const vm = require('node:vm');
    const code = fs.readFileSync(process.argv[1], 'utf8');
    const storage = new Map();
    const sessionStorage = {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)};
    const makeNode = () => ({
      value: '', validity: {valid: true}, children: [], querySelectorAll: () => [], addEventListener() {},
      setAttribute() {}, append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
    });
    function openChat() {
      const fields = new Map();
      const document = {
        createElement: makeNode, createTextNode: text => ({textContent: text}),
        querySelector: id => {
          if (!fields.has(id)) fields.set(id, makeNode());
          return fields.get(id);
        },
      };
      return vm.runInNewContext(code + '; ({rememberExchange, messages})',
        {document, sessionStorage, fetch: () => new Promise(() => {})});
    }
    const firstPage = openChat();
    for (let i = 0; i < 20; i++) firstPage.rememberExchange('Question ' + i, 'Reply');
    firstPage.rememberExchange('When is it due?', {
      answer: 'After the internship [1]', mode: 'generated', policy: 'Payment note',
      sources: [{id: 1, title: 'Agreement', page: 12, snippet: 'Source text', url: '/documents/agreement#page=12'}],
    });
    const {messages} = openChat();
    assert.equal(messages.children.length, 40);
    assert.equal(messages.children[0].textContent, 'Question 1');
    assert.equal(messages.children.at(-2).textContent, 'When is it due?');
    const reply = messages.children.at(-1);
    assert.equal(reply.children[1].textContent, 'Payment note');
    assert.equal(reply.children[2].children[1].textContent, '[1]');
    assert.equal(reply.children[3].children[0].children[2].href, '/documents/agreement#page=12');
    """
    result = run(
        [node, "-e", script, str(Path(__file__).resolve().parents[1] / "static" / "chat.js")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_about_page_lists_projects_and_shared_navigation(client):
    response = client.get("/about")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "<h1>Moses Agiga Ikpe</h1>" in response.text
    assert "<title>About the creator: Moses Agiga Ikpe · Learn2Earn Agreement Assistant</title>" in response.text
    assert '<meta name="description" content="Meet Moses Agiga Ikpe,' in response.text
    for repo in (
        "learn2earn-agreement-rag", "Nigerian-Law-Ai", "chess_coach", "ai-coding-lms",
        "company_policy_qa_assistant", "github_autopusher", "online-pharmacy", "loan_app",
        "assessments", "algorithms", "python-task-manager", "python-contact-book",
    ):
        assert f'href="https://github.com/Hash-Noone/{repo}"' in response.text
    assert 'class="brand-identity" href="/"' in response.text
    assert response.text.count('<a class="back-to-assistant" href="/">← Back to the assistant</a>') == 2
    assert all(f'id="{section}-title"' in response.text for section in ("skills", "work", "learning"))
    assert response.text.count("<strong>What I built:</strong>") == 8
    assert "<strong>What I practiced:</strong>" in response.text
    assert 'id="theme-toggle"' in response.text
    assert "Get in touch" in response.text
    assert 'href="https://wa.me/2349032022318"' in response.text
    assert client.get("/").text.count('href="/about"') == 2


def test_home_and_sources(client):
    home = client.get("/").text
    assert "crossorigin=\"use-credentials\"" in home
    assert 'id="theme-toggle"' in home
    assert client.get("/static/theme.js").status_code == 200
    assert 'for="modular-support modular-months stipend-cohort unpaid-months"' in home
    assert '<option value="njfp">NJFP — ₦0 counted</option>' in home
    assert 'aria-describedby="unpaid-note"' in home
    assert 'href="mailto:ikpeosas@gmail.com?subject=Learn2Earn%20Assistant%20%E2%80%93%20change%20request&amp;body=Page%20or%20section%3A%0D%0A%0D%0AWhat%20should%20change%3F%0D%0A">Request a change</a>' in home
    assert 'aria-label="Contact and social links"' in home
    assert '<link rel="stylesheet" href="/static/styles.css?v=' in home
    assert '<script src="/static/chat.js?v=' in home
    socials = home.split('<ul class="social-links">', 1)[1].split("</ul>", 1)[0]
    assert socials.count('<svg width="14" height="14"') == 4
    assert socials.split("</svg>", 1)[1].split("</a>", 1)[0].strip() == "WhatsApp"
    for url in (
        "https://wa.me/2349032022318",
        "https://github.com/Hash-Noone",
        "https://www.linkedin.com/in/osas-ikpe/",
        "mailto:ikpeosas@gmail.com",
    ):
        assert f'href="{url}" target="_blank" rel="noopener"' in home
    manifest = client.get("/static/manifest.webmanifest").json()
    assert manifest["name"] == "Learn2Earn Agreement Assistant"
    assert manifest["theme_color"] == "#ffffff"
    assert client.get("/static/learn2earn-logo.svg").headers["content-type"] == "image/svg+xml"
    for icon in manifest["icons"]:
        assert client.get(icon["src"]).content.startswith(b"\x89PNG")
    assert client.get("/api/health").json() == {"status": "ok", "documents": 3}
    documents = client.get("/api/documents").json()
    assert {doc["id"] for doc in documents} == {"agreement", "addendum", "summary"}
    for document in documents:
        response = client.get(document["url"])
        assert response.headers["content-type"] == "application/pdf"
        assert response.content.startswith(b"%PDF-")
    assert client.get("/documents/unknown").status_code == 404


def test_ask_without_key_shows_excerpts_and_distinguishes_stipend_rule(client):
    response = client.post(
        "/api/ask",
        json={"question": "How is the Legacy Cash Stipend counted in my repayment balance?", "document": "addendum"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["mode"] == "extractive"
    assert "2×" in data["policy"]
    assert "₦100,000 → ₦200,000" in data["policy"]
    assert "do not explicitly specify" in data["policy"]
    assert data["sources"]
    for source in data["sources"]:
        assert source["document"] == "addendum"
        assert source["snippet"]
        assert f'[{source["id"]}]' in data["answer"]
        assert source["url"] == f'/documents/addendum#page={source["page"]}'


def test_ask_validation_and_unknown_question(client):
    assert client.post("/api/ask", json={"question": "   "}).status_code == 422
    assert client.post("/api/ask", json={"question": " \t\n "}).json() == client.post(
        "/api/ask", json={"question": ""}
    ).json()
    assert client.post("/api/ask", json={"question": "What are the fees?", "document": "other"}).status_code == 422
    data = client.post("/api/ask", json={"question": "xyzzynonexistent"}).json()
    assert data["mode"] == "no_match"
    assert data["sources"] == []


@pytest.mark.parametrize(
    "question",
    [
        "What formula does this tool use for Legacy Cash payments?",
        "How does the tool calculate the amount paid back?",
        "How does the tool calculate the amount of the payment?",
        "What multiplier is used for approved support?",
        "How much will I owe if I receive ₦100,000?",
        "How are monthly instalments calculated?",
        "How is each monthly installment calculated?",
        "How does the app calculate the amount that must be repaid?",
    ],
)
def test_calculation_questions_show_the_app_repayment_rule(client, question):
    response = client.post("/api/ask", json={"question": question})
    assert response.status_code == 200
    data = response.json()
    assert "2× the amount of support actually received" in data["policy"]
    assert "₦100,000 → ₦200,000" in data["policy"]


def test_calculating_the_work_placement_deadline_does_not_show_repayment_policy(client):
    response = client.post("/api/ask", json={"question": "How is the work placement deadline calculated?"})
    assert response.status_code == 200
    assert response.json()["sources"]
    assert response.json()["policy"] is None


@pytest.mark.parametrize(
    ("status_code", "answer", "mode", "cited"),
    [
        (200, "The stipend ends on February 1, 2027. [1]", "generated", [1]),
        (200, "The stipend ends on February 1, 2027. [1, 2]", "generated", [1, 2]),
        (200, "The supplied documents do not provide enough information to answer this question.", "generated", []),
        (200, "The stipend never ends.", "extractive", []),
        (200, "Unsupported citation. [1, 99]", "extractive", []),
        (429, "", "extractive", []),
    ],
)
def test_gemini_or_fallback(client, monkeypatch, status_code, answer, mode, cited):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    gemini_calls = 0

    async def fake_post(url, *, headers, json):
        nonlocal gemini_calls
        gemini_calls += 1
        assert url.endswith(":generateContent")
        assert headers["x-goog-api-key"] == "test-key"
        instruction = json["systemInstruction"]["parts"][0]["text"]
        assert "2×" in instruction and "including the Legacy Cash Stipend" in instruction
        assert "do not repeat it verbatim" in instruction
        assert "state the 2× rule explicitly" in instruction
        return httpx.Response(
            status_code,
            request=httpx.Request("POST", url),
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": answer}]}}]},
        )

    monkeypatch.setattr(app.state.http, "post", fake_post)
    data = client.post(
        "/api/ask", json={"question": "When does the Legacy Cash Stipend end?", "document": "addendum"}
    ).json()
    assert data["mode"] == mode
    assert all(s["document"] == "addendum" for s in data["sources"])
    if mode == "generated":
        assert [s["id"] for s in data["sources"]] == cited
        assert data["answer"] == answer.replace("[1, 2]", "[1] [2]")
        if cited:
            assert "2×" in data["policy"]
        else:
            assert data["policy"] is None
    repeat = client.post(
        "/api/ask", json={"question": "WHEN does the Legacy   Cash Stipend end?!", "document": "addendum"}
    )
    assert repeat.status_code == 200
    assert repeat.headers["X-Questions-Remaining"] == "0"
    if mode == "generated":
        assert repeat.json() == {**data, "cached": True}
        assert gemini_calls == 1
    else:
        assert repeat.json() == data
        assert gemini_calls == 2


def test_answer_cache_is_scoped_to_document_filter(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = 0

    async def fake_post(url, **kwargs):
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "See the terms. [1]"}]}}]},
        )

    monkeypatch.setattr(app.state.http, "post", fake_post)
    for document in ("addendum", "summary"):
        answer = client.post("/api/ask", json={"question": "When does the stipend end?", "document": document})
        assert answer.status_code == 200
        assert answer.json()["sources"][0]["document"] == document
        assert "cached" not in answer.json()
    assert calls == 2


def test_cached_legacy_cash_guidance_is_independent_of_question_spacing(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    async def fake_post(url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "See the terms. [1]"}]}}]},
        )

    monkeypatch.setattr(app.state.http, "post", fake_post)
    first = client.post("/api/ask", json={"question": "What does Legacy  Cash mean?"}).json()
    repeat = client.post("/api/ask", json={"question": "What does Legacy Cash mean?"}).json()
    assert "2×" in first["policy"]
    assert repeat == {**first, "cached": True}


def test_answer_cache_evicts_least_recently_used():
    cache = AnswerCache(2)
    first, second, third = (("first", "all"), ("second", "all"), ("third", "all"))
    cache.put(first, {"answer": "first"})
    cache.put(second, {"answer": "second"})
    assert cache.get(first) == {"answer": "first"}
    cache.put(third, {"answer": "third"})
    assert cache.get(second) is None
    assert cache.get(first) == {"answer": "first"}
    assert cache.get(third) == {"answer": "third"}
