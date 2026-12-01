import json
import threading
from django.db import close_old_connections, transaction

from .llm import call_llm, is_llm_configured
from .models import ImportJob, Review, ReviewTheme

BATCH_SIZE = 50

SYSTEM_PROMPT = """You classify app-store reviews for a food delivery app into themes, sub-themes, and sentiments.

Instructions:
- A review can have multiple themes (e.g. cold food and late delivery -> 2 items).
- Watch for sarcasm: check both the text and star rating (1-5) before choosing positive/negative/neutral.
- Use short, broad Title Case names for "theme" (1-3 words) and specific names for "sub_theme" (2-4 words).
- Reuse names from "known_themes" when they fit so naming stays consistent, OR create a new theme/sub_theme if the review mentions a new topic.
- If a review has no real feedback (e.g. ".", "ok", "hmm", "asdf", emojis only), return:
  [{"theme": "NONE", "sub_theme": "NONE", "sentiment": "neutral"}]

Return JSON in this exact format:
{
  "results": [
    {
      "review_id": "...",
      "items": [{"theme": "...", "sub_theme": "...", "sentiment": "positive|negative|neutral"}]
    }
  ]
}"""


def _has_no_words(text):
    s = (text or "").strip()
    return not s or not any(c.isalnum() for c in s)


def _clean_item(item):
    theme = str(item.get("theme") or "NONE").strip()[:120]
    sub_theme = str(item.get("sub_theme") or "NONE").strip()[:120]
    sentiment = str(item.get("sentiment") or "neutral").strip().lower()
    if sentiment not in ("positive", "negative", "neutral"):
        sentiment = "neutral"
    if theme.upper() == "NONE":
        return "NONE", "NONE", "neutral"
    return theme, sub_theme, sentiment


def run_extraction_for_job(job_id):
    try:
        job = ImportJob.objects.get(pk=job_id)
        if not is_llm_configured():
            job.status = ImportJob.STATUS_FAILED
            job.error_message = "No LLM API key configured."
            job.save()
            return

        job.status = ImportJob.STATUS_PROCESSING
        job.save(update_fields=["status", "updated_at"])

        reviews = list(Review.objects.all().order_by("review_id"))
        extracted = {}
        to_classify = []

        for r in reviews:
            if _has_no_words(r.review_text):
                extracted[r.review_id] = [("NONE", "NONE", "neutral")]
            else:
                to_classify.append(r)

        known_themes = {}
        for i in range(0, len(to_classify), BATCH_SIZE):
            batch = to_classify[i : i + BATCH_SIZE]
            payload = {
                "known_themes": known_themes,
                "reviews": [
                    {"review_id": r.review_id, "rating": r.rating, "review_text": r.review_text}
                    for r in batch
                ],
            }
            data = call_llm(SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False))
            for entry in data.get("results", []):
                rid = str(entry.get("review_id") or "").strip()
                if not rid:
                    continue
                items = [_clean_item(x) for x in entry.get("items", [])] or [("NONE", "NONE", "neutral")]
                extracted[rid] = items
                for t, st, _ in items:
                    if t != "NONE":
                        subs = known_themes.setdefault(t, [])
                        if st not in subs and len(subs) < 10:
                            subs.append(st)

            job.processed_reviews = min(len(extracted), len(reviews))
            job.save(update_fields=["processed_reviews", "updated_at"])

        rows_to_save = []
        for r in reviews:
            items = extracted.get(r.review_id) or [("NONE", "NONE", "neutral")]
            seen = {}
            for t, st, sent in items:
                if (t, st) not in seen:
                    seen[(t, st)] = sent
            if len(seen) > 1 and ("NONE", "NONE") in seen:
                seen.pop(("NONE", "NONE"))
            for (t, st), sent in seen.items():
                rows_to_save.append(ReviewTheme(review=r, theme=t, sub_theme=st, sentiment=sent))

        with transaction.atomic():
            ReviewTheme.objects.all().delete()
            ReviewTheme.objects.bulk_create(rows_to_save, batch_size=500)
            job.status = ImportJob.STATUS_COMPLETED
            job.processed_reviews = len(reviews)
            job.save(update_fields=["status", "processed_reviews", "updated_at"])

    except Exception as exc:
        ImportJob.objects.filter(pk=job_id).update(
            status=ImportJob.STATUS_FAILED,
            error_message=str(exc)[:1000],
        )


def _background_worker(job_id):
    close_old_connections()
    try:
        run_extraction_for_job(job_id)
    finally:
        close_old_connections()


def start_extraction_background(job_id):
    t = threading.Thread(target=_background_worker, args=(job_id,), daemon=True)
    t.start()
    return t
