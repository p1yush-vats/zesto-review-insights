from django.db import models


class ImportJob(models.Model):
    STATUS_PENDING = "pending"
    STATUS_PROCESSING = "processing"
    STATUS_COMPLETED = "completed"
    STATUS_FAILED = "failed"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_PROCESSING, "Processing"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FAILED, "Failed"),
    ]

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    total_reviews = models.PositiveIntegerField(default=0)
    processed_reviews = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"ImportJob({self.id}, {self.status}, {self.processed_reviews}/{self.total_reviews})"


class Review(models.Model):
    review_id = models.CharField(max_length=64, primary_key=True)
    date = models.DateField(db_index=True)
    city = models.CharField(max_length=100, db_index=True)
    platform = models.CharField(max_length=50, db_index=True)
    rating = models.PositiveSmallIntegerField(db_index=True)
    review_text = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "review_id"]

    def __str__(self) -> str:
        return f"{self.review_id} ({self.rating}*)"


class ReviewTheme(models.Model):
    SENTIMENT_POSITIVE = "positive"
    SENTIMENT_NEGATIVE = "negative"
    SENTIMENT_NEUTRAL = "neutral"

    SENTIMENT_CHOICES = [
        (SENTIMENT_POSITIVE, "Positive"),
        (SENTIMENT_NEGATIVE, "Negative"),
        (SENTIMENT_NEUTRAL, "Neutral"),
    ]

    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="themes")
    theme = models.CharField(max_length=120, db_index=True)
    sub_theme = models.CharField(max_length=120, db_index=True)
    sentiment = models.CharField(max_length=16, choices=SENTIMENT_CHOICES, db_index=True)

    class Meta:
        unique_together = ("review", "theme", "sub_theme")
        indexes = [
            models.Index(fields=["theme", "sub_theme", "sentiment"]),
        ]

    def __str__(self) -> str:
        return f"{self.review_id}: {self.theme} / {self.sub_theme} ({self.sentiment})"
