import csv
import io
import json
import re
from collections import defaultdict
from datetime import date

from django.db import connection, transaction
from django.db.models import Avg, Count, Q
from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .extractor import start_extraction_background
from .llm import call_llm, is_llm_configured
from .models import ImportJob, Review, ReviewTheme


def _filter_queryset(qs, params, prefix=""):
    city = (params.get("city") or "").strip()
    platform = (params.get("platform") or "").strip()
    month = (params.get("month") or "").strip()
    rating = (params.get("rating") or "").strip()

    if city:
        qs = qs.filter(**{f"{prefix}city": city})
    if platform:
        qs = qs.filter(**{f"{prefix}platform": platform})
    if month and re.match(r"^\d{4}-\d{2}$", month):
        y, m = map(int, month.split("-"))
        qs = qs.filter(**{f"{prefix}date__year": y, f"{prefix}date__month": m})
    if rating and rating.isdigit():
        qs = qs.filter(**{f"{prefix}rating": int(rating)})
    return qs


@api_view(["GET"])
def health(request):
    connection.ensure_connection()
    return Response({"status": "ok", "llm_configured": is_llm_configured()})


@api_view(["GET"])
def status_view(request):
    job = ImportJob.objects.order_by("-id").first()
    return Response(
        {
            "llm_configured": is_llm_configured(),
            "job": {
                "id": job.id,
                "status": job.status,
                "total_reviews": job.total_reviews,
                "processed_reviews": job.processed_reviews,
                "error_message": job.error_message,
            }
            if job
            else None,
            "filters": {
                "cities": list(Review.objects.values_list("city", flat=True).distinct().order_by("city")),
                "platforms": list(Review.objects.values_list("platform", flat=True).distinct().order_by("platform")),
                "months": [d.strftime("%Y-%m") for d in Review.objects.dates("date", "month", order="ASC")],
                "ratings": list(Review.objects.values_list("rating", flat=True).distinct().order_by("rating")),
            },
        }
    )


@api_view(["POST"])
def import_reviews(request):
    uploaded = request.FILES.get("file")
    if not uploaded:
        return Response({"error": "Missing 'file' in multipart upload."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        text = uploaded.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return Response({"error": "CSV must be UTF-8 encoded."}, status=status.HTTP_400_BAD_REQUEST)

    reader = csv.DictReader(io.StringIO(text))
    cols = {c.strip().lower() for c in (reader.fieldnames or []) if c}
    required = {"review_id", "date", "city", "platform", "rating", "review_text"}
    if not required.issubset(cols):
        return Response({"error": f"Missing columns: {sorted(required - cols)}"}, status=status.HTTP_400_BAD_REQUEST)

    reviews = []
    seen = set()
    for i, raw in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        rid = row.get("review_id", "")
        if not rid or rid in seen:
            continue
        seen.add(rid)
        try:
            reviews.append(
                Review(
                    review_id=rid,
                    date=date.fromisoformat(row["date"][:10]),
                    city=row["city"] or "Unknown",
                    platform=row["platform"] or "Unknown",
                    rating=max(1, min(5, int(float(row["rating"])))),
                    review_text=row.get("review_text", ""),
                )
            )
        except (ValueError, KeyError) as exc:
            return Response({"error": f"Bad CSV row {i}: {exc}"}, status=status.HTTP_400_BAD_REQUEST)

    if not reviews:
        return Response({"error": "CSV has no valid rows."}, status=status.HTTP_400_BAD_REQUEST)

    llm_ready = is_llm_configured()
    with transaction.atomic():
        ReviewTheme.objects.all().delete()
        Review.objects.all().delete()
        ImportJob.objects.all().delete()
        Review.objects.bulk_create(reviews, batch_size=500)
        job = ImportJob.objects.create(
            status=ImportJob.STATUS_PENDING if llm_ready else ImportJob.STATUS_FAILED,
            total_reviews=len(reviews),
            error_message="" if llm_ready else "No LLM API key configured in .env.",
        )

    if llm_ready:
        transaction.on_commit(lambda: start_extraction_background(job.id))

    return Response(
        {"job_id": job.id, "status": job.status, "total_reviews": len(reviews), "llm_configured": llm_ready},
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
def export_labels_csv(request):
    job = ImportJob.objects.order_by("-id").first()
    if not job or job.status in (ImportJob.STATUS_PENDING, ImportJob.STATUS_PROCESSING):
        return Response({"status": job.status if job else "no_import"}, status=status.HTTP_202_ACCEPTED)
    if job.status == ImportJob.STATUS_FAILED:
        return Response({"status": "failed", "error": job.error_message}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["review_id", "theme", "sub_theme", "sentiment"])
    for rt in ReviewTheme.objects.order_by("review_id", "theme", "sub_theme"):
        writer.writerow([rt.review_id, rt.theme, rt.sub_theme, rt.sentiment])

    resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="labels.csv"'
    return resp


@api_view(["GET"])
def insights(request):
    reviews_qs = _filter_queryset(Review.objects.all(), request.query_params)
    theme_qs = _filter_queryset(ReviewTheme.objects.all(), request.query_params, prefix="review__")

    themes_map = {}
    none_count = 0
    pos_total = neg_total = neu_total = 0

    for row in theme_qs.values("theme", "sub_theme", "sentiment").annotate(c=Count("id")):
        t, st, sent, c = row["theme"], row["sub_theme"], row["sentiment"], row["c"]
        if t == "NONE":
            none_count += c
            continue
        if sent == "positive":
            pos_total += c
        elif sent == "negative":
            neg_total += c
        else:
            neu_total += c

        entry = themes_map.setdefault(
            t, {"theme": t, "total": 0, "positive": 0, "negative": 0, "neutral": 0, "sub_themes": {}}
        )
        entry["total"] += c
        entry[sent] += c

        sub = entry["sub_themes"].setdefault(
            st, {"sub_theme": st, "total": 0, "positive": 0, "negative": 0, "neutral": 0}
        )
        sub["total"] += c
        sub[sent] += c

    distinct_counts = dict(
        theme_qs.exclude(theme="NONE")
        .values("theme")
        .annotate(n=Count("review_id", distinct=True))
        .values_list("theme", "n")
    )

    themes_list = []
    for entry in themes_map.values():
        themes_list.append(
            {
                "theme": entry["theme"],
                "review_count": distinct_counts.get(entry["theme"], entry["total"]),
                "total": entry["total"],
                "positive": entry["positive"],
                "negative": entry["negative"],
                "neutral": entry["neutral"],
                "sub_themes": sorted(entry["sub_themes"].values(), key=lambda x: -x["total"]),
            }
        )
    themes_list.sort(key=lambda x: -x["review_count"])

    # monthly breakdown for the trend table
    monthly = defaultdict(lambda: {"reviews": set(), "positive": 0, "negative": 0, "neutral": 0, "neg_themes": defaultdict(int)})
    for rt in theme_qs.select_related("review"):
        m = rt.review.date.strftime("%Y-%m")
        monthly[m]["reviews"].add(rt.review_id)
        if rt.theme != "NONE":
            monthly[m][rt.sentiment] += 1
            if rt.sentiment == "negative":
                monthly[m]["neg_themes"][rt.theme] += 1

    monthly_trend = []
    for m in sorted(monthly):
        d = monthly[m]
        top_neg = max(d["neg_themes"].items(), key=lambda x: x[1])[0] if d["neg_themes"] else None
        monthly_trend.append(
            {
                "month": m,
                "review_count": len(d["reviews"]),
                "positive": d["positive"],
                "negative": d["negative"],
                "neutral": d["neutral"],
                "top_negative_theme": top_neg,
            }
        )

    avg = reviews_qs.aggregate(avg=Avg("rating"))["avg"]
    return Response(
        {
            "summary": {
                "total_reviews": reviews_qs.count(),
                "avg_rating": round(avg, 2) if avg else 0.0,
                "positive_mentions": pos_total,
                "negative_mentions": neg_total,
                "neutral_mentions": neu_total,
                "none_count": none_count,
            },
            "themes": themes_list,
            "monthly_trend": monthly_trend,
        }
    )


@api_view(["GET"])
def reviews_list(request):
    qs = _filter_queryset(Review.objects.all(), request.query_params)
    theme = (request.query_params.get("theme") or "").strip()
    sub_theme = (request.query_params.get("sub_theme") or "").strip()
    search = (request.query_params.get("q") or "").strip()

    if theme or sub_theme:
        f = Q()
        if theme:
            f &= Q(themes__theme=theme)
        if sub_theme:
            f &= Q(themes__sub_theme=sub_theme)
        qs = qs.filter(f).distinct()

    if search:
        qs = qs.filter(review_text__icontains=search)

    total = qs.count()
    items = [
        {
            "review_id": r.review_id,
            "date": r.date.isoformat(),
            "city": r.city,
            "platform": r.platform,
            "rating": r.rating,
            "review_text": r.review_text,
            "themes": [
                {"theme": t.theme, "sub_theme": t.sub_theme, "sentiment": t.sentiment}
                for t in r.themes.all()
            ],
        }
        for r in qs.prefetch_related("themes")[:100]
    ]
    return Response({"total": total, "reviews": items})


@api_view(["POST"])
def ask_insights(request):
    question = str((request.data or {}).get("question") or "").strip()
    if not question:
        return Response({"error": "Question is required."}, status=status.HTTP_400_BAD_REQUEST)
    if not is_llm_configured():
        return Response({"error": "No LLM API key configured."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    total_reviews = Review.objects.count()
    if total_reviews == 0:
        return Response({"answer": "No reviews imported yet.", "evidence_review_ids": []})

    theme_counts = list(
        ReviewTheme.objects.values("theme", "sub_theme", "sentiment").annotate(count=Count("id")).order_by("-count")
    )
    city_counts = list(
        Review.objects.values("city").annotate(reviews=Count("review_id"), avg_rating=Avg("rating")).order_by("-reviews")
    )
    platform_counts = list(
        Review.objects.values("platform").annotate(reviews=Count("review_id"), avg_rating=Avg("rating")).order_by("-reviews")
    )

    words = [w for w in re.findall(r"[a-zA-Z0-9]{3,}", question.lower())][:6]
    q_filter = Q()
    for w in words:
        q_filter |= Q(review_text__icontains=w) | Q(city__icontains=w) | Q(themes__theme__icontains=w)
    samples = list((Review.objects.filter(q_filter).distinct() if words else Review.objects.all()).prefetch_related("themes")[:30])
    if not samples:
        samples = list(Review.objects.prefetch_related("themes")[:25])

    db_facts = {
        "total_reviews": total_reviews,
        "theme_counts": theme_counts,
        "city_counts": [
            {"city": c["city"], "reviews": c["reviews"], "avg_rating": round(c["avg_rating"], 2)}
            for c in city_counts
        ],
        "platform_counts": [
            {"platform": p["platform"], "reviews": p["reviews"], "avg_rating": round(p["avg_rating"], 2)}
            for p in platform_counts
        ],
        "sample_reviews": [
            {
                "review_id": r.review_id,
                "date": r.date.isoformat(),
                "city": r.city,
                "platform": r.platform,
                "rating": r.rating,
                "text": r.review_text,
            }
            for r in samples
        ],
    }

    prompt = (
        "Answer the product manager's question using ONLY the exact numbers in db_facts. "
        "Include 2-5 supporting review_ids from sample_reviews in evidence_review_ids whenever relevant. "
        "If the data doesn't cover the question, say so and return []. "
        'Return JSON: {"answer": "...", "evidence_review_ids": ["..."]}.'
    )
    try:
        data = call_llm(prompt, json.dumps({"question": question, "db_facts": db_facts}, ensure_ascii=False))
    except Exception as exc:
        return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

    raw_ids = [str(x) for x in data.get("evidence_review_ids", [])]
    valid_ids = list(Review.objects.filter(review_id__in=raw_ids).values_list("review_id", flat=True))
    return Response({"answer": data.get("answer", ""), "evidence_review_ids": valid_ids})
