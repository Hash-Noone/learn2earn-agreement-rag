const form = document.querySelector("#ask-form");
const question = document.querySelector("#question");
const filter = document.querySelector("#filter");
const send = document.querySelector("#send");
const messages = document.querySelector("#messages");
const starters = document.querySelector("#starters");
const starterButtons = [...starters.querySelectorAll("button")];
const quota = document.querySelector("#question-quota");
const chatHistoryKey = "learn2earn-chat-history";
const chatHistoryLimit = 20;
let questionsRemaining;
let resetTimer;
let asking = false;

function setAsking(busy) {
  asking = busy;
  send.disabled = busy || questionsRemaining === 0;
  starterButtons.forEach(button => { button.disabled = send.disabled; });
}

function showQuota(response) {
  if (!response.headers.has("X-Questions-Remaining")) return;
  questionsRemaining = Number(response.headers.get("X-Questions-Remaining"));
  const limit = response.headers.get("X-Question-Limit");
  quota.textContent = `${questionsRemaining} of ${limit} questions left today`;
  if (questionsRemaining === 0) quota.textContent += " · Resets at midnight Lagos time (WAT).";
  clearTimeout(resetTimer);
  const resetIn = Number(response.headers.get("X-Question-Reset-In"));
  resetTimer = setTimeout(refreshQuota, resetIn * 1000);
}

async function refreshQuota() {
  if (asking) {
    resetTimer = setTimeout(refreshQuota, 1000);
    return;
  }
  setAsking(true);
  try {
    const response = await fetch("/api/ask/quota");
    if (!response.ok) throw new Error("Quota request failed");
    showQuota(response);
  } catch {
    questionsRemaining = undefined;
    quota.textContent = "Question limit unavailable. Try asking a question.";
  } finally {
    setAsking(false);
  }
}

const make = (tag, className, text) => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
};

function showAnswer(bubble, data) {
  const modes = {
    generated: "Agreement answer",
    extractive: "Document excerpts",
    no_match: "No matching passage",
  };
  bubble.replaceChildren(make("span", "mode", modes[data.mode]));
  if (data.policy) bubble.append(make("p", "answer-policy", data.policy));
  const answer = make("p", "answer");
  const sources = make("div", "sources");
  const byId = new Map();
  for (const source of data.sources) {
    const details = make("details");
    details.open = data.mode === "extractive";
    const summary = make("summary", "", "[" + source.id + "] " + source.title + " · PDF p. " + source.page);
    const link = make("a", "", "Open PDF page ↗");
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener";
    details.append(summary, make("blockquote", "", source.snippet), link);
    sources.append(details);
    byId.set(String(source.id), { details, summary });
  }
  for (const part of data.answer.split(/(\[\d+\])/)) {
    const citation = byId.get(part.slice(1, -1));
    if (citation && /^\[\d+\]$/.test(part)) {
      const button = make("button", "citation", part);
      button.type = "button";
      button.setAttribute("aria-label", "Show source " + part.slice(1, -1));
      button.addEventListener("click", () => {
        citation.details.open = true;
        citation.summary.focus();
      });
      answer.append(button);
    } else {
      answer.append(document.createTextNode(part));
    }
  }
  bubble.append(answer);
  if (data.sources.length) bubble.append(sources);
}

function addExchange(text) {
  const prompt = make("div", "bubble user", text);
  const reply = make("article", "bubble assistant");
  messages.append(prompt, reply);
  return reply;
}

function renderReply(bubble, result) {
  if (typeof result === "string") bubble.textContent = result;
  else showAnswer(bubble, result);
}

function readChatHistory() {
  try {
    const exchanges = JSON.parse(sessionStorage.getItem(chatHistoryKey));
    if (Array.isArray(exchanges)) return exchanges.slice(-chatHistoryLimit);
  } catch {}
  return [];
}

function restoreChat() {
  for (const entry of readChatHistory()) {
    if (typeof entry?.question !== "string") continue;
    const result = entry.reply;
    if (typeof result === "string" || (typeof result?.answer === "string" && Array.isArray(result.sources))) {
      renderReply(addExchange(entry.question), result);
    }
  }
  messages.scrollTop = messages.scrollHeight;
}

function rememberExchange(question, reply) {
  try {
    const entries = [...readChatHistory(), {question, reply}];
    sessionStorage.setItem(chatHistoryKey, JSON.stringify(entries.slice(-chatHistoryLimit)));
  } catch {}
}

async function ask(text) {
  if (send.disabled || text.length < 3) return;
  const selectedFilter = filter.value;
  question.value = "";
  setAsking(true);
  const reply = addExchange(text);
  reply.textContent = "Searching the agreements…";
  reply.setAttribute("aria-busy", "true");
  messages.scrollTop = messages.scrollHeight;
  let result;
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: text, document: selectedFilter }),
    });
    showQuota(response);
    if (response.status === 429) {
      result = (await response.json()).detail;
      if (!question.value) question.value = text;
    } else {
      if (!response.ok) throw new Error("Request failed");
      result = await response.json();
    }
    renderReply(reply, result);
  } catch {
    result = "The assistant couldn’t be reached. Please try again.";
    renderReply(reply, result);
    if (!question.value) question.value = text;
  } finally {
    rememberExchange(text, result);
    reply.removeAttribute("aria-busy");
    setAsking(false);
    messages.scrollTop += reply.getBoundingClientRect().top - messages.getBoundingClientRect().top - 10;
  }
}

form.noValidate = true;
question.addEventListener("input", () => question.setCustomValidity(""));
form.addEventListener("submit", event => {
  event.preventDefault();
  question.value = question.value.trim();
  question.setCustomValidity(question.value && question.value.length < question.minLength
    ? "Enter at least 3 characters."
    : "");
  if (question.reportValidity()) ask(question.value);
});
for (const button of starterButtons) {
  button.addEventListener("click", () => ask(button.textContent));
}
restoreChat();
refreshQuota();

const modularSupport = document.querySelector("#modular-support");
const modularMonths = document.querySelector("#modular-months");
const stipendCohort = document.querySelector("#stipend-cohort");
const unpaidMonths = document.querySelector("#unpaid-months");
const stipendAdjustment = document.querySelector("#stipend-adjustment");
const njfpNote = document.querySelector("#njfp-note");
const marchNote = document.querySelector("#march-note");
const estimateBreakdown = document.querySelector("#estimate-breakdown");
const estimate = document.querySelector("#estimate");
const naira = new Intl.NumberFormat("en-NG", {
  style: "currency",
  currency: "NGN",
  minimumFractionDigits: 0,
});
const stipendStartMonths = {march: 2026 * 12 + 2, july: 2026 * 12 + 6};
const lastStipendMonth = 2027 * 12;

function updateEstimate() {
  const cohort = stipendCohort.value;
  const firstMonth = stipendStartMonths[cohort];
  stipendAdjustment.hidden = firstMonth === undefined;
  unpaidMonths.disabled = stipendAdjustment.hidden;
  njfpNote.hidden = cohort !== "njfp";
  marchNote.hidden = cohort !== "march";
  if (![modularSupport, modularMonths, unpaidMonths].every(input => input.validity.valid)) {
    estimateBreakdown.textContent = "";
    estimate.value = "Enter a valid amount and whole months.";
    return;
  }
  const now = new Date();
  const currentMonth = now.getFullYear() * 12 + now.getMonth();
  const scheduledMonths = firstMonth === undefined
    ? 0
    : Math.max(0, Math.min(currentMonth, lastStipendMonth) - firstMonth + 1);
  const paidMonths = Math.max(0, scheduledMonths - Number(unpaidMonths.value));
  const monthlyKobo = Math.round(Number(modularSupport.value) * 100);
  const months = Number(modularMonths.value || (monthlyKobo > 0 ? 1 : 0));
  const modularKobo = monthlyKobo * months;
  const stipendKobo = paidMonths * 10_000_000;
  const modularPeriod = monthlyKobo > 0 ? ` (${months} ${months === 1 ? "month" : "months"})` : "";
  estimateBreakdown.textContent = `Modular support: ${naira.format(modularKobo / 100)}${modularPeriod}. Stipend: ${naira.format(stipendKobo / 100)} (${paidMonths} of ${scheduledMonths} months counted as paid).`;
  estimate.value = naira.format((modularKobo + stipendKobo) * 2 / 100);
}

modularSupport.addEventListener("input", updateEstimate);
modularMonths.addEventListener("input", updateEstimate);
stipendCohort.addEventListener("change", updateEstimate);
unpaidMonths.addEventListener("input", updateEstimate);
updateEstimate();
