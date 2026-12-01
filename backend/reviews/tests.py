import csv
import io
import json
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from .extractor import run_extraction_for_job
from .models import ImportJob, Review, ReviewTheme


SAMPLE_CSV = (
    "review_id,date,city,platform,rating,review_text\n"
    'REV-1,2026-08-01,Mumbai,android,2,"Food was cold and delivery took 75 mins"\n'
    'REV-2,2026-08-15,Delhi,ios,5,"Super fast delivery and hot biryani"\n'
    'REV-3,2026-09-02,Pune,android,1,"."\n'
)


class ReviewInsightsAPITests(TestCase):
    def test_health_endpoint(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

    def test_import_pending_export_and_completed_csv(self):
        csv_file = SimpleUploadedFile("reviews.csv", SAMPLE_CSV.encode("utf-8"), content_type="text/csv")
        with patch("reviews.views.is_llm_configured", return_value=True), patch(
            "reviews.views.start_extraction_background"
        ) as mock_bg:
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.post("/api/import", {"file": csv_file})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Review.objects.count(), 3)
        mock_bg.assert_called_once()

        # should return non-200 while still processing
        pending_export = self.client.get("/api/export/labels.csv")
        self.assertEqual(pending_export.status_code, 202)

        job = ImportJob.objects.first()

        def fake_call_llm(system_prompt, user_prompt, json_mode=True):
            payload = json.loads(user_prompt)
            if "reviews" in payload:
                return {
                    "results": [
                        {
                            "review_id": "REV-1",
                            "items": [
                                {"theme": "Food Quality", "sub_theme": "Temperature", "sentiment": "negative"},
                                {"theme": "Delivery", "sub_theme": "Delivery Time", "sentiment": "negative"},
                            ],
                        },
                        {
                            "review_id": "REV-2",
                            "items": [
                                {"theme": "Delivery", "sub_theme": "Delivery Time", "sentiment": "positive"},
                                {"theme": "Food Quality", "sub_theme": "Temperature", "sentiment": "positive"},
                            ],
                        },
                    ]
                }
            return {"mapping": []}

        with patch("reviews.extractor.is_llm_configured", return_value=True), patch(
            "reviews.extractor.call_llm", side_effect=fake_call_llm
        ):
            run_extraction_for_job(job.id)

        done_export = self.client.get("/api/export/labels.csv")
        self.assertEqual(done_export.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(done_export.content.decode("utf-8"))))
        self.assertEqual(len(rows), 5)
        none_rows = [r for r in rows if r["review_id"] == "REV-3"]
        self.assertEqual(none_rows, [{"review_id": "REV-3", "theme": "NONE", "sub_theme": "NONE", "sentiment": "neutral"}])

    def test_insights_filters_and_review_drilldown(self):
        r1 = Review.objects.create(
            review_id="REV-10", date="2026-08-01", city="Mumbai", platform="android", rating=1, review_text="Late order"
        )
        r2 = Review.objects.create(
            review_id="REV-11", date="2026-09-01", city="Delhi", platform="ios", rating=5, review_text="Great taste"
        )
        ReviewTheme.objects.create(review=r1, theme="Delivery", sub_theme="Delivery Time", sentiment="negative")
        ReviewTheme.objects.create(review=r2, theme="Food Quality", sub_theme="Taste", sentiment="positive")

        res = self.client.get("/api/insights?city=Mumbai")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["summary"]["total_reviews"], 1)
        self.assertEqual(len(data["themes"]), 1)
        self.assertEqual(data["themes"][0]["theme"], "Delivery")

        drill = self.client.get("/api/reviews?theme=Food+Quality")
        self.assertEqual(drill.status_code, 200)
        self.assertEqual(drill.json()["total"], 1)
        self.assertEqual(drill.json()["reviews"][0]["review_id"], "REV-11")

    def test_ask_filters_invalid_evidence_ids(self):
        Review.objects.create(
            review_id="REV-100", date="2026-08-01", city="Pune", platform="ios", rating=2, review_text="Slow delivery"
        )
        with patch("reviews.views.is_llm_configured", return_value=True), patch(
            "reviews.views.call_llm",
            return_value={"answer": "1 review in Pune.", "evidence_review_ids": ["REV-100", "FAKE-999"]},
        ):
            res = self.client.post(
                "/api/ask",
                data=json.dumps({"question": "What happened in Pune?"}),
                content_type="application/json",
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["evidence_review_ids"], ["REV-100"])

    def test_missing_llm_key_does_not_crash(self):
        csv_file = SimpleUploadedFile("reviews.csv", SAMPLE_CSV.encode("utf-8"), content_type="text/csv")
        with patch("reviews.views.is_llm_configured", return_value=False), patch(
            "reviews.extractor.is_llm_configured", return_value=False
        ):
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.post("/api/import", {"file": csv_file})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["llm_configured"], False)
        job = ImportJob.objects.first()
        self.assertEqual(job.status, ImportJob.STATUS_FAILED)
        self.assertIn("No LLM API key configured", job.error_message)
        export_res = self.client.get("/api/export/labels.csv")
        self.assertNotEqual(export_res.status_code, 200)

