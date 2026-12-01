import { useEffect, useRef, useState } from "react";

const DEMO_VIDEO_URL = "https://youtu.be/1NmljBRFQVw";

function toYoutubeEmbed(url) {
  const m = url.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([A-Za-z0-9_-]{6,})/);
  return m ? `https://www.youtube.com/embed/${m[1]}` : "";
}

function DemoVideoPage() {
  const embedUrl = toYoutubeEmbed(DEMO_VIDEO_URL);
  return (
    <div className="card" style={{ maxWidth: 820, fontSize: 14 }}>
      <h2 style={{ marginTop: 0 }}>Demo Video</h2>
      {!DEMO_VIDEO_URL ? (
        <p className="muted">
          Unlisted YouTube walkthrough link will be added here right after upload.
        </p>
      ) : (
        <>
          <p>
            Watch on YouTube:{" "}
            <a href={DEMO_VIDEO_URL} target="_blank" rel="noreferrer">
              {DEMO_VIDEO_URL}
            </a>
          </p>
          {embedUrl && (
            <div style={{ position: "relative", paddingBottom: "56.25%", height: 0, marginTop: 12 }}>
              <iframe
                src={embedUrl}
                title="Zesto Review Insights Demo"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                allowFullScreen
                style={{
                  position: "absolute",
                  top: 0,
                  left: 0,
                  width: "100%",
                  height: "100%",
                  border: 0,
                  borderRadius: 6,
                }}
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}

function SplitBar({ positive, negative, neutral, total }) {
  if (!total) return <div className="bar" />;
  return (
    <div className="bar">
      <div style={{ width: `${(positive / total) * 100}%`, background: "#22c55e" }} />
      <div style={{ width: `${(negative / total) * 100}%`, background: "#ef4444" }} />
      <div style={{ width: `${(neutral / total) * 100}%`, background: "#94a3b8" }} />
    </div>
  );
}

function HowItWorksPage() {
  return (
    <div className="card" style={{ maxWidth: 820, lineHeight: 1.6, fontSize: 14 }}>
      <h2 style={{ marginTop: 0 }}>How I built this (and why)</h2>
      <p>
        The goal here was to build something a PM (Priya) can open and understand in under a minute
        without reading hundreds of app-store reviews one by one.
      </p>

      <h3>1. How the data flows</h3>
      <p>
        When a CSV is uploaded to <code>/api/import</code>, Django saves all the raw reviews into
        Postgres right away and kicks off a background thread so the HTTP request doesn&apos;t hang
        or time out. While that thread is running, <code>/api/export/labels.csv</code> returns{" "}
        <code>202</code>, and once it finishes it returns the <code>200</code> CSV.
      </p>

      <h3>2. Why I batched reviews &amp; avoided hardcoding themes</h3>
      <p>
        Instead of hitting the LLM 300 times (one per review) which is slow and burns free-tier
        rate limits fast, the worker sends batches of 50 reviews at a time (~6 requests total).
        After each batch, it passes the theme names discovered so far into the next batch so labels
        stay consistent across the whole dataset, while still letting the model create brand new
        themes whenever unseen topics show up. Empty, punctuation-only, or gibberish reviews get
        tagged as <code>NONE</code>.
      </p>

      <h3>3. Why the data model looks like this</h3>
      <p>
        I kept it to three tables: <code>Review</code> (one row per review),{" "}
        <code>ReviewTheme</code> (one row per review + theme + sub-theme + sentiment, since a
        single review can complain about cold food and love the delivery speed), and{" "}
        <code>ImportJob</code> to track background progress for the UI and CSV export endpoint.
      </p>

      <h3>4. Why I added Monthly Trend &amp; Ask About Reviews</h3>
      <p>
        Overall totals only tell half the story - if a bad app update shipped in October, you want to
        see that spike right away, so I added the Monthly Trend table with each month&apos;s top
        complaint (clickable to filter). I also wired up <code>/api/ask</code> so Priya can ask
        quick questions, grounded strictly in numbers computed from Postgres alongside matching
        review IDs.
      </p>

      <h3>5. What I&apos;d improve next</h3>
      <p>
        In production I&apos;d swap the in-process Python thread for a proper worker queue (like
        Celery/Redis) so a container restart wouldn&apos;t drop an in-progress import, and add a
        quick post-processing pass to merge near-duplicate theme names like &ldquo;Payment&rdquo;
        vs &ldquo;App Experience&rdquo;.
      </p>
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState("dashboard");
  const [statusData, setStatusData] = useState(null);
  const [insights, setInsights] = useState(null);
  const [reviews, setReviews] = useState({ total: 0, reviews: [] });
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");

  const [city, setCity] = useState("");
  const [platform, setPlatform] = useState("");
  const [month, setMonth] = useState("");
  const [rating, setRating] = useState("");
  const [selectedTheme, setSelectedTheme] = useState("");
  const [selectedSubTheme, setSelectedSubTheme] = useState("");
  const [search, setSearch] = useState("");

  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [askAnswer, setAskAnswer] = useState(null);
  const [askError, setAskError] = useState("");

  const fileRef = useRef(null);

  function filterQuery(extra = {}) {
    const p = new URLSearchParams();
    if (city) p.set("city", city);
    if (platform) p.set("platform", platform);
    if (month) p.set("month", month);
    if (rating) p.set("rating", rating);
    Object.entries(extra).forEach(([k, v]) => {
      if (v) p.set(k, v);
    });
    return p.toString();
  }

  async function loadStatus() {
    const res = await fetch("/api/status");
    const data = await res.json();
    setStatusData(data);
    return data;
  }

  async function loadInsights() {
    setLoading(true);
    try {
      const res = await fetch(`/api/insights?${filterQuery()}`);
      setInsights(await res.json());
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }

  async function loadReviews() {
    const qs = filterQuery({ theme: selectedTheme, sub_theme: selectedSubTheme, q: search.trim() });
    const res = await fetch(`/api/reviews?${qs}`);
    setReviews(await res.json());
  }

  useEffect(() => {
    loadStatus().catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    loadInsights();
  }, [city, platform, month, rating]);

  useEffect(() => {
    loadReviews();
  }, [city, platform, month, rating, selectedTheme, selectedSubTheme, search]);

  const jobStatus = statusData?.job?.status;
  useEffect(() => {
    if (jobStatus !== "pending" && jobStatus !== "processing") return;
    const id = setInterval(async () => {
      const next = await loadStatus();
      if (next?.job?.status === "completed") {
        loadInsights();
        loadReviews();
      }
    }, 2000);
    return () => clearInterval(id);
  }, [jobStatus]);

  async function handleUpload(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError("");
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/import", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Upload failed");
      setSelectedTheme("");
      setSelectedSubTheme("");
      setAskAnswer(null);
      await loadStatus();
      await loadInsights();
      await loadReviews();
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  }

  async function handleAsk(e) {
    e.preventDefault();
    if (!question.trim()) return;
    setAsking(true);
    setAskError("");
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: question.trim() }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Request failed");
      setAskAnswer(data);
    } catch (err) {
      setAskError(err.message);
    } finally {
      setAsking(false);
    }
  }

  const filterOpts = statusData?.filters || { cities: [], platforms: [], months: [], ratings: [] };
  const summary = insights?.summary || {};
  const themes = insights?.themes || [];
  const monthlyTrend = insights?.monthly_trend || [];
  const hasData = (statusData?.job?.total_reviews || 0) > 0;
  const isRunning = jobStatus === "pending" || jobStatus === "processing";

  return (
    <div className="page">
      <div className="header">
        <div>
          <h1>Zesto Review Insights</h1>
          <p className="muted">See what customers are talking about and inspect the reviews behind each theme.</p>
        </div>
        <div className="row">
          <button
            className={`btn ${page === "dashboard" ? "btn-primary" : ""}`}
            onClick={() => setPage("dashboard")}
          >
            Dashboard
          </button>
          <button
            className={`btn ${page === "notes" ? "btn-primary" : ""}`}
            onClick={() => setPage("notes")}
          >
            How I Built This
          </button>
          <button
            className={`btn ${page === "video" ? "btn-primary" : ""}`}
            onClick={() => setPage("video")}
          >
            Demo Video
          </button>
          <input ref={fileRef} type="file" accept=".csv" hidden onChange={handleUpload} />
          <button className="btn" onClick={() => fileRef.current?.click()} disabled={uploading}>
            {uploading ? "Uploading..." : "Import CSV"}
          </button>
          <a
            className="btn"
            href="/api/export/labels.csv"
            style={{ pointerEvents: jobStatus === "completed" ? "auto" : "none", opacity: jobStatus === "completed" ? 1 : 0.5 }}
          >
            Export labels.csv
          </a>
        </div>
      </div>

      {page === "notes" ? (
        <HowItWorksPage />
      ) : page === "video" ? (
        <DemoVideoPage />
      ) : (
        <>

      {statusData && !statusData.llm_configured && (
        <div className="banner banner-warn">
          No LLM API key configured. Add <code>GEMINI_API_KEY</code>, <code>OPENAI_API_KEY</code>,{" "}
          <code>GROQ_API_KEY</code>, or <code>ANTHROPIC_API_KEY</code> to <code>.env</code> and restart.
        </div>
      )}

      {isRunning && (
        <div className="banner banner-info">
          Analyzing reviews: {statusData.job.processed_reviews} / {statusData.job.total_reviews}...
        </div>
      )}

      {jobStatus === "failed" && statusData?.job?.error_message && (
        <div className="banner banner-err">{statusData.job.error_message}</div>
      )}

      {error && <div className="banner banner-err">{error}</div>}

      {!hasData && !loading ? (
        <div className="card" style={{ textAlign: "center", padding: 36 }}>
          <p className="muted">No reviews yet. Click "Import CSV" to upload reviews.</p>
        </div>
      ) : (
        <>
          <div className="stats">
            <div className="card">
              <div className="muted">Reviews</div>
              <div className="stat-val">{summary.total_reviews ?? 0}</div>
            </div>
            <div className="card">
              <div className="muted">Avg Rating</div>
              <div className="stat-val">{summary.avg_rating ? `${summary.avg_rating} ★` : "—"}</div>
            </div>
            <div className="card">
              <div className="muted">Sentiment Mentions</div>
              <div className="stat-val" style={{ fontSize: 18 }}>
                <span style={{ color: "#16a34a" }}>+{summary.positive_mentions ?? 0}</span> /{" "}
                <span style={{ color: "#dc2626" }}>-{summary.negative_mentions ?? 0}</span>
              </div>
            </div>
            <div className="card">
              <div className="muted">NONE (No content)</div>
              <div className="stat-val">
                <button
                  className="btn"
                  onClick={() => {
                    setSelectedTheme("NONE");
                    setSelectedSubTheme("");
                  }}
                >
                  {summary.none_count ?? 0}
                </button>
              </div>
            </div>
          </div>

          <div className="card filters row">
            <strong style={{ fontSize: 13 }}>Filters:</strong>
            <select value={city} onChange={(e) => setCity(e.target.value)}>
              <option value="">All Cities</option>
              {filterOpts.cities.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select value={platform} onChange={(e) => setPlatform(e.target.value)}>
              <option value="">All Platforms</option>
              {filterOpts.platforms.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <select value={month} onChange={(e) => setMonth(e.target.value)}>
              <option value="">All Months</option>
              {filterOpts.months.map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
            <select value={rating} onChange={(e) => setRating(e.target.value)}>
              <option value="">All Ratings</option>
              {filterOpts.ratings.map((r) => <option key={r} value={String(r)}>{r} ★</option>)}
            </select>
            {(city || platform || month || rating || selectedTheme) && (
              <button
                className="btn"
                onClick={() => {
                  setCity("");
                  setPlatform("");
                  setMonth("");
                  setRating("");
                  setSelectedTheme("");
                  setSelectedSubTheme("");
                }}
              >
                Reset
              </button>
            )}
          </div>

          <div className="grid-2">
            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Themes & Sub-themes</h3>
              {loading ? (
                <p className="muted">Loading...</p>
              ) : themes.length === 0 ? (
                <p className="muted">{isRunning ? "Extracting themes..." : "No themes for these filters."}</p>
              ) : (
                themes.map((t) => {
                  const isSelected = selectedTheme === t.theme;
                  return (
                    <div key={t.theme} className={`theme-box ${isSelected ? "selected" : ""}`}>
                      <button
                        className="theme-btn"
                        onClick={() => {
                          setSelectedTheme(isSelected && !selectedSubTheme ? "" : t.theme);
                          setSelectedSubTheme("");
                        }}
                      >
                        <div className="theme-head">
                          <span>{t.theme}</span>
                          <span style={{ fontSize: 12, fontWeight: 500 }}>
                            {t.review_count} reviews (
                            <span style={{ color: "#16a34a" }}>+{t.positive}</span>{" "}
                            <span style={{ color: "#dc2626" }}>-{t.negative}</span>)
                          </span>
                        </div>
                        <SplitBar positive={t.positive} negative={t.negative} neutral={t.neutral} total={t.total} />
                      </button>

                      {isSelected && (
                        <div className="sub-list">
                          {t.sub_themes.map((st) => (
                            <button
                              key={st.sub_theme}
                              className={`sub-btn ${selectedSubTheme === st.sub_theme ? "selected" : ""}`}
                              onClick={() =>
                                setSelectedSubTheme(selectedSubTheme === st.sub_theme ? "" : st.sub_theme)
                              }
                            >
                              <span>{st.sub_theme}</span>
                              <span>+{st.positive} / -{st.negative}</span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>

            <div className="card">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <h3 style={{ margin: 0, fontSize: 15 }}>
                  Reviews {selectedTheme ? `(${selectedTheme}${selectedSubTheme ? ` / ${selectedSubTheme}` : ""})` : ""}
                </h3>
                <span className="muted">{reviews.total} total</span>
              </div>

              <div className="row" style={{ marginBottom: 10 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  placeholder="Search text..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                {selectedTheme && (
                  <button className="btn" onClick={() => { setSelectedTheme(""); setSelectedSubTheme(""); }}>
                    All
                  </button>
                )}
              </div>

              <div className="reviews-list">
                {reviews.reviews.map((r) => (
                  <div key={r.review_id} className="review-item">
                    <div className="muted" style={{ marginBottom: 4 }}>
                      <strong>{r.review_id}</strong> · {r.rating}★ · {r.city} · {r.platform} · {r.date}
                    </div>
                    <div>{r.review_text || "(empty)"}</div>
                    <div>
                      {r.themes.map((t, i) => (
                        <span key={i} className={`tag tag-${t.sentiment}`}>
                          {t.theme} / {t.sub_theme} ({t.sentiment})
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="grid-2" style={{ marginTop: 14 }}>
            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Monthly Trend</h3>
              <table>
                <thead>
                  <tr>
                    <th>Month</th>
                    <th>Reviews</th>
                    <th>Pos / Neg</th>
                    <th>Top Complaint</th>
                  </tr>
                </thead>
                <tbody>
                  {monthlyTrend.map((m) => (
                    <tr key={m.month} style={{ cursor: "pointer" }} onClick={() => setMonth(month === m.month ? "" : m.month)}>
                      <td><strong>{m.month}</strong></td>
                      <td>{m.review_count}</td>
                      <td>+{m.positive} / -{m.negative}</td>
                      <td>{m.top_negative_theme || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Ask About Reviews</h3>
              <form className="row" onSubmit={handleAsk} style={{ marginBottom: 10 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  placeholder="e.g. Which city complains most about delivery?"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                />
                <button className="btn btn-primary" disabled={asking || !question.trim() || !statusData?.llm_configured}>
                  {asking ? "..." : "Ask"}
                </button>
              </form>
              {askError && <div className="banner banner-err">{askError}</div>}
              {askAnswer && (
                <div style={{ fontSize: 13 }}>
                  <p style={{ marginTop: 0 }}>{askAnswer.answer}</p>
                  {askAnswer.evidence_review_ids?.map((id) => (
                    <span key={id} className="tag tag-neutral">{id}</span>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
      </>
      )}
    </div>
  );
}
