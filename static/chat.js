const form = document.querySelector("#ask-form");
const question = document.querySelector("#question");
const filter = document.querySelector("#filter");
const send = document.querySelector("#send");
const messages = document.querySelector("#messages");
const starters = document.querySelector("#starters");
const starterButtons = [...starters.querySelectorAll("button")];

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

async function ask(text) {
  if (send.disabled || text.length < 3) return;
  const selectedFilter = filter.value;
  question.value = "";
  send.disabled = true;
  starterButtons.forEach(button => { button.disabled = true; });
  const prompt = make("div", "bubble user", text);
  const reply = make("article", "bubble assistant", "Searching the agreements…");
  reply.setAttribute("aria-busy", "true");
  messages.append(prompt, reply);
  messages.scrollTop = messages.scrollHeight;
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: text, document: selectedFilter }),
    });
    if (!response.ok) throw new Error("Request failed");
    showAnswer(reply, await response.json());
  } catch {
    reply.textContent = "The assistant couldn’t be reached. Please try again.";
    if (!question.value) question.value = text;
  } finally {
    reply.removeAttribute("aria-busy");
    send.disabled = false;
    starterButtons.forEach(button => { button.disabled = false; });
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

const modularSupport = document.querySelector("#modular-support");
const modularMonths = document.querySelector("#modular-months");
const stipendMonths = document.querySelector("#stipend-months");
const estimate = document.querySelector("#estimate");
const naira = new Intl.NumberFormat("en-NG", {
  style: "currency",
  currency: "NGN",
  minimumFractionDigits: 0,
});

function updateEstimate() {
  if (![modularSupport, modularMonths, stipendMonths].every(input => input.validity.valid)) {
    estimate.value = "Enter a valid amount and whole months.";
    return;
  }
  const modularKobo = Math.round(Number(modularSupport.value) * 100) * Number(modularMonths.value);
  const stipendKobo = Number(stipendMonths.value) * 10_000_000;
  estimate.value = naira.format((modularKobo + stipendKobo) * 2 / 100);
}

modularSupport.addEventListener("input", updateEstimate);
modularMonths.addEventListener("input", updateEstimate);
stipendMonths.addEventListener("input", updateEstimate);
updateEstimate();
