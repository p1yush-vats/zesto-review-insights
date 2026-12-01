# Zesto Review Insights

Dashboard for Priya (PM at Zesto) to inspect customer review themes, sentiment, and underlying reviews. Built with React (Vite), Django REST Framework, and PostgreSQL.

- **Demo Video (Unlisted):** https://youtu.be/1NmljBRFQVw

## How to Run

1. Copy `.env.example` to `.env` and add one LLM key (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, or `ANTHROPIC_API_KEY`).
2. Start everything:
```bash
docker compose up --build
```
- UI: `http://localhost:3000` (or `${WEB_PORT}`)
- API: `http://localhost:8000/api/health` (or `${API_PORT}`)
- Migrations run on container start (`backend/reviews/migrations/0001_initial.py` is included).
- The app still starts if `.env` has no LLM key and shows a warning banner in the UI.
- If `LLM_MODEL` is left empty, it defaults to `gemini-flash-lite-latest`, `gpt-4o-mini`, `llama-3.3-70b-versatile`, or `claude-3-5-haiku-latest` based on whichever key is set.

Tests:
```bash
docker compose exec backend python manage.py test reviews
```

## Product

- **Who uses it:** Priya (Product Manager at Zesto) to see top customer complaints/praise at a glance, filter by city/platform/month/rating, and read the exact reviews behind any theme.
- **One feature I chose:** **Monthly Trend table** showing review volume, positive/negative split, and the top complaint theme for each month (clicking a row filters the dashboard to that month). I picked this because overall totals hide whether an issue spiked recently after an update.
- **Bonus:** Added `POST /api/ask` ("Ask About Reviews" card) which passes computed database counts and matching sample reviews to the LLM.
- **Left out on purpose:** Auth/login, complex chart libraries, and manual theme editing to keep the scope focused and easy to scan in under a minute.

## Architecture

- **Models (`backend/reviews/models.py`):**
  - `ImportJob`: tracks background extraction state (`pending`, `processing`, `completed`, `failed`) and progress count.
  - `Review`: `review_id` (PK), `date`, `city`, `platform`, `rating`, `review_text`.
  - `ReviewTheme`: foreign key to `Review`, `theme`, `sub_theme`, `sentiment`.
- **Main Endpoints (`backend/reviews/urls.py`):**
  - `GET /api/health`
  - `POST /api/import`: parses the CSV, saves reviews, and triggers background extraction (`201`).
  - `GET /api/export/labels.csv`: returns `202` while processing, `200` CSV when ready.
  - `GET /api/status`, `GET /api/insights`, `GET /api/reviews`, `POST /api/ask`.
- **Where theme-finding runs:** Runs in a background `threading.Thread` (`backend/reviews/extractor.py`) triggered after the CSV rows commit. That keeps `POST /api/import` fast instead of timing out on 300+ reviews. Reviews are processed in batches of 50, passing previously seen themes forward so labels stay consistent without hardcoding any fixed list.

## How Well It Works

Tested on `data/reviews.csv` (300 reviews) with `gemini-flash-lite-latest` and `python3 ../candidate_pack/check_labels.py my_labels.csv`:

```
your theme                     reviews  ->  our theme                 overlap F1
Food Quality                        89  ->  Food Quality              0.99
Delivery                            85  ->  Delivery                  1.00
Customer Support                    59  ->  Customer Support          0.98
App Experience                      47  ->  App Experience            0.78
Pricing                             47  ->  Pricing & Offers          0.91
Packaging                           44  ->  Packaging                 0.99
Order Accuracy                      40  ->  Order Accuracy            1.00
Payment                             31  ->  App Experience            0.50
NONE                                11  ->  NONE                      1.00

theme precision 0.98  recall 0.98  F1 0.98
sentiment accuracy 1.00 on 435 shared (review, theme) pairs
```

Two cases it got wrong / split differently:
1. **`VAL-00015`** (*"Wallet balance not getting used at checkout. Every single time."*): grouped payment/wallet issues into a separate `Payment` theme instead of under `App Experience`.
2. **`VAL-00158`** (*"So, app runs smoothly, never crashed once."*): created two `App Experience` sub-theme rows (`App Crash` and `Smooth UI`) instead of one.

## AI Tools Used

- **Gemini (`gemini-flash-lite-latest`)**: used for the app's batch theme/sentiment extraction and `/api/ask`.
- **Antigravity / Gemini**: used as an assistant when stuck on bugs (e.g. Postgres test connection handling) and to speed up boilerplate, unit tests, and docs under a tight deadline.

## What I'd Do Next

- Move background processing from an in-process thread to a persistent worker queue so jobs survive server restarts.
- Add a small merge/cleanup pass on theme names if batching ever produces two similar spellings.
