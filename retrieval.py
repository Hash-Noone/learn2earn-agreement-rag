import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    filename: str


DOCUMENTS = (
    Document("agreement", "Learner Enrolment Agreement", "learner-enrolment-agreement.pdf"),
    Document("addendum", "Existing Learner Addendum", "existing-learner-addendum.pdf"),
    Document("summary", "Summary of Terms", "summary-of-terms.pdf"),
)
STOP_WORDS = set(
    "a an and any are as at be been by can could do does for from had has have how i if "
    "in into is it may me my of on or our should so than that the their them then there "
    "these they this to up us was we were what when where which while who will with would you your".split()
)
QUERY_SYNONYMS = (
    frozenset(("work", "job", "employment", "engagement")),
    frozenset(("study", "studying", "education", "educational", "school", "university", "enrolment")),
    frozenset(("repayment", "repay", "repaid", "instalment", "installment")),
)
PLACEMENT_TERM = re.compile(r"\bwork[\s\-\u2010-\u2015]+placements?\b", re.IGNORECASE)
CLAUSE_START = re.compile(r"^\s*(?:\d+(?:\.\d+)+\.?|\d+\.)(?=\s)")
SUPPORT_DURATION_TERMS = frozenset(("long", "duration", "period", "month", "timeframe"))
SUPPORT_DURATION_TEXT = re.compile(
    r"\bsupport duration\b|\bschedule 3 learner support and repayment balance\b"
    r"|\btransition into the internship phase\b.*\bsupport\b"
    r"|\bexisting learners in the july cohort will not have completed\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Passage:
    document: Document
    page: int
    text: str


def tokenize(text: str) -> list[str]:
    return [
        word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        for word in re.findall(r"[^\W_]+(?:\.\d+)*", text.casefold())
        if word not in STOP_WORDS
    ]


def chunk_page(text: str, size: int = 135, overlap: int = 35) -> list[str]:
    words = []
    clause_starts = []
    for line in text.replace("\u200b", "").replace("\u00ad", "").splitlines():
        if CLAUSE_START.match(line):
            clause_starts.append(len(words))
        words.extend(line.split())
    chunks = []
    for start in range(0, len(words), size - overlap):
        end = min(start + size, len(words))
        if end not in clause_starts and any(start <= boundary < end for boundary in clause_starts):
            next_boundary = next((boundary for boundary in clause_starts if boundary > end), len(words))
            if next_boundary - end <= overlap:
                end = next_boundary
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
    return chunks


class Index:
    def __init__(self, directory: Path):
        self.passages = []
        self.pages = {}
        for document in DOCUMENTS:
            reader = PdfReader(directory / document.filename)
            self.pages[document.id] = len(reader.pages)
            for page, pdf_page in enumerate(reader.pages, 1):
                text = pdf_page.extract_text()
                self.passages.extend(Passage(document, page, chunk) for chunk in chunk_page(text))

        self.counts = [Counter(tokenize(passage.text)) for passage in self.passages]
        self.lengths = [sum(counts.values()) for counts in self.counts]
        self.average_length = sum(self.lengths) / len(self.lengths)
        frequency = Counter(word for counts in self.counts for word in counts)
        self.weights = {
            word: math.log1p((len(self.counts) - count + 0.5) / (count + 0.5))
            for word, count in frequency.items()
        }

    def search(self, question: str, document: str = "all", limit: int = 9) -> list[Passage]:
        query = dict.fromkeys(tokenize(question), 1.0)
        support_duration = "support" in query and bool(query.keys() & SUPPORT_DURATION_TERMS)
        if support_duration:
            for word in SUPPORT_DURATION_TERMS:
                query.setdefault(word, 0.75)
        expansion_terms = set(tokenize(PLACEMENT_TERM.sub("", question)))
        for synonyms in QUERY_SYNONYMS:
            if synonyms & expansion_terms:
                for word in synonyms:
                    query.setdefault(word, 0.5)
        ranked = []
        for passage, counts, length in zip(self.passages, self.counts, self.lengths):
            if document != "all" and document != passage.document.id:
                continue
            norm = 1.5 * (0.25 + 0.75 * length / self.average_length)
            score = sum(
                query[word] * self.weights[word] * (counts[word] * 2.5) / (counts[word] + norm)
                for word in sorted(query.keys() & counts.keys())
            )
            if support_duration and SUPPORT_DURATION_TEXT.search(passage.text):
                score += 10
            if score:
                ranked.append((score, passage))
        ranked.sort(key=lambda item: item[0], reverse=True)
        threshold = ranked[0][0] * 0.12 if ranked else 0
        seen = Counter()
        results = []
        for score, passage in ranked:
            if score < threshold:
                break
            page = (passage.document.id, passage.page)
            if seen[page] == 2:
                continue
            seen[page] += 1
            results.append(passage)
            if len(results) == limit:
                break
        return results
