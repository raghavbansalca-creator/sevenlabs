"""Reads the Manager Playbook. Matching is by plain words, so the same question always gets the same entry."""

import re

import frappe
from frappe.utils import cint

from office_customizations.office_customisation.manager import core

ANSWER_CATEGORIES = ("Standard answer", "How we do it", "Definition of done")
STOPWORDS = set(
	"a an the is are was were be been am i you he she it we they my your our their this that these those "
	"to of in on at for from by with and or not no yes do does did done can could should would will shall "
	"what when where which who whom how why please pls kindly sir maam mam hi hello ok okay thanks thank "
	"me us them him her its as if so but have has had need needs want wants get got any some there here "
	"about into over under again also just now today tomorrow task tasks work".split()
)


def _entries():
	cached = frappe.cache.get_value("slv_manager_playbook")
	if cached is None:
		cached = frappe.get_all(
			"Manager Playbook",
			filters={"enabled": 1},
			fields=[
				"name", "title", "category", "keywords", "task_type", "project", "content",
				"weight", "review_required", "reviewer",
			],
			order_by="weight desc, modified desc",
			limit=0,
		)
		frappe.cache.set_value("slv_manager_playbook", cached, expires_in_sec=300)
	return [frappe._dict(e) for e in cached]


def _phrases(entry):
	return [k.strip().lower() for k in (entry.keywords or "").split(",") if k.strip()]


def _words(text):
	return [w for w in re.findall(r"[a-z0-9][a-z0-9\-/&]+", (text or "").lower()) if w not in STOPWORDS and len(w) > 2]


def _has_phrase(phrase, text_lower):
	return bool(re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text_lower))


def search(query, categories=ANSWER_CATEGORIES, limit=3):
	"""Entries that fit the words in `query`, best first. `confident` means a listed phrase appeared."""
	text_lower = (query or "").lower()
	words = set(_words(query))
	results = []
	for entry in _entries():
		if categories and entry.category not in categories:
			continue
		phrase_hits = [p for p in _phrases(entry) if _has_phrase(p, text_lower)]
		title_hits = words & set(_words(entry.title))
		score = 3 * len(phrase_hits) + 2 * len(title_hits)
		if score <= 0:
			continue
		results.append(
			frappe._dict(
				name=entry.name,
				title=entry.title,
				category=entry.category,
				content=entry.content,
				score=score,
				confident=bool(phrase_hits) or len(title_hits) >= 2,
			)
		)
	results.sort(key=lambda r: -r.score)
	return results[:limit]


def suggest_keywords(text, limit=4):
	"""Two-word phrases from a question, for an answer being saved. Single common words would match too widely."""
	raw = re.findall(r"[a-z0-9][a-z0-9\-/&]*", (text or "").lower())
	pairs = []
	for first, second in zip(raw, raw[1:]):
		if first not in STOPWORDS and second not in STOPWORDS and len(first) > 2 and len(second) > 2:
			pair = f"{first} {second}"
			if pair not in pairs:
				pairs.append(pair)
	if pairs:
		return pairs[:limit]
	return sorted(set(_words(text)), key=len, reverse=True)[:2]


def must_ask_manager(text):
	"""An 'Always ask me' entry whose words appear in the text, or None."""
	text_lower = (text or "").lower()
	for entry in _entries():
		if entry.category == "Always ask me" and any(_has_phrase(p, text_lower) for p in _phrases(entry)):
			return entry
	return None


def _fits_task(entry, task):
	if entry.task_type and task.get("type") and entry.task_type == task.get("type"):
		return True
	if entry.project and task.get("project") and entry.project == task.get("project"):
		return True
	subject = (task.get("subject") or "").lower()
	return any(_has_phrase(p, subject) for p in _phrases(entry))


def review_rule(task):
	"""Whether this task may be closed without review. With no matching entry, review is required."""
	for entry in _entries():
		if entry.category == "Definition of done" and _fits_task(entry, task):
			return frappe._dict(
				review_required=bool(cint(entry.review_required)),
				reviewer=entry.reviewer or core.manager_user(),
				entry=entry.name,
				title=entry.title,
			)
	return frappe._dict(review_required=True, reviewer=core.manager_user(), entry=None, title=None)


def priority_boost(task):
	"""(weight, title) of the strongest Priority entry that fits the task."""
	best = (0, None)
	for entry in _entries():
		if entry.category == "Priority" and cint(entry.weight) > best[0] and _fits_task(entry, task):
			best = (cint(entry.weight), entry.title)
	return best


def digest():
	"""Titles only, for the agent's brief. Full text comes from assistant.playbook_entries."""
	return [
		{
			"name": e.name,
			"category": e.category,
			"title": e.title,
			"keywords": e.keywords,
			"weight": cint(e.weight),
			"review_required": cint(e.review_required) if e.category == "Definition of done" else None,
		}
		for e in _entries()
	]
