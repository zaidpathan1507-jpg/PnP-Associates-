from sqlalchemy import text


# Single statement so the cards, charts and recent tables share a PostgreSQL snapshot.
DASHBOARD = text("""
WITH bounds AS (
    SELECT CAST(:start_date AS date) AS start_day, CAST(:end_date AS date) AS end_day,
           CAST(:today AS date) AS today, CAST(:upload_start AS timestamptz) AS upload_start,
           CAST(:upload_end AS timestamptz) AS upload_end
), records AS (
    SELECT r.assessor_id, r.surveillance_date AS day, r.outcome,
           lower(btrim(r.completion_status)) IN
             ('completed', 'full', 'full completed', 'full_completed', 'nc', 'non-conformity', 'non_conformity') AS completed
    FROM surveillance_records r CROSS JOIN bounds b
    WHERE r.surveillance_date BETWEEN b.start_day AND b.end_day
), stats AS (
    SELECT count(*) FILTER (WHERE completed) AS completed_zed_ids,
           count(*) FILTER (WHERE day = (SELECT today FROM bounds)) AS today_records,
           count(*) FILTER (WHERE completed AND outcome = 'full') AS full_completed,
           count(*) FILTER (WHERE outcome = 'nc') AS nc_records,
           count(*) FILTER (WHERE outcome IS NULL) AS unclassified
    FROM records
), daily_counts AS (
    SELECT day, count(*) AS total, count(*) FILTER (WHERE completed) AS completed
    FROM records GROUP BY day
), daily AS (
    SELECT days.day::date AS day, coalesce(d.total, 0) AS total, coalesce(d.completed, 0) AS completed
    FROM bounds b CROSS JOIN LATERAL generate_series(b.start_day::timestamp, b.end_day::timestamp, interval '1 day') days(day)
    LEFT JOIN daily_counts d ON d.day = days.day::date
), performance AS (
    SELECT u.id, u.full_name AS name, u.login_id, count(*) AS total,
           count(*) FILTER (WHERE r.completed) AS completed, count(*) FILTER (WHERE r.outcome = 'nc') AS nc
    FROM records r JOIN users u ON u.id = r.assessor_id GROUP BY u.id
    ORDER BY completed DESC, total DESC, u.full_name, u.id LIMIT 10
), payments_in_range AS (
    SELECT p.id, p.reference, p.currency, p.amount, p.date AS day, p.status, p.assessor_id, p.worker_id,
           lower(btrim(p.status)) IN ('paid', 'settled', 'completed') AS paid,
           lower(btrim(p.status)) IN ('unpaid', 'outstanding', 'pending', 'due', 'overdue') AS outstanding
    FROM payments p CROSS JOIN bounds b
    WHERE p.date BETWEEN b.start_day AND b.end_day AND p.amount <> 'NaN'::numeric
), financial_entries AS (
    SELECT currency, day, amount, true AS paid, false AS outstanding FROM payments_in_range WHERE paid
    UNION ALL
    SELECT balances.currency, balances.payable_on, balances.outstanding, false, true
    FROM payment_balances balances CROSS JOIN bounds b
    WHERE balances.outstanding > 0 AND balances.payable_on BETWEEN b.start_day AND b.end_day
), payment_totals AS (
    SELECT currency, coalesce(sum(amount) FILTER (WHERE paid), 0)::text AS paid,
           coalesce(sum(amount) FILTER (WHERE outstanding), 0)::text AS outstanding
    FROM financial_entries GROUP BY currency
), monthly_counts AS (
    SELECT date_trunc('month', day::timestamp)::date AS month, currency,
           coalesce(sum(amount) FILTER (WHERE paid), 0) AS paid,
           coalesce(sum(amount) FILTER (WHERE outstanding), 0) AS outstanding
    FROM financial_entries GROUP BY 1, 2
), monthly AS (
    SELECT months.month::date AS month, t.currency, coalesce(c.paid, 0)::text AS paid,
           coalesce(c.outstanding, 0)::text AS outstanding
    FROM bounds b CROSS JOIN payment_totals t
    CROSS JOIN LATERAL generate_series(date_trunc('month', b.start_day::timestamp),
      date_trunc('month', b.end_day::timestamp), interval '1 month') months(month)
    LEFT JOIN monthly_counts c ON c.month = months.month::date AND c.currency = t.currency
), uploads AS (
    SELECT s.id, s.uploaded_at, s.surveillance_id, r.zed_id, r.company, u.full_name AS assessor
    FROM uploaded_screenshots s JOIN surveillance_records r ON r.id = s.surveillance_id
    JOIN users u ON u.id = r.assessor_id CROSS JOIN bounds b
    WHERE s.uploaded_at >= b.upload_start AND s.uploaded_at < b.upload_end
    ORDER BY s.uploaded_at DESC, s.id LIMIT 5
), recent_payments AS (
    SELECT p.id, p.reference, p.currency, p.amount::text, p.day, p.status, coalesce(u.full_name, w.full_name) AS assessor
    FROM payments_in_range p LEFT JOIN users u ON u.id = p.assessor_id
    LEFT JOIN project_workers w ON w.id = p.worker_id
    ORDER BY p.day DESC, p.id LIMIT 5
)
SELECT jsonb_build_object(
    'summary', to_jsonb(stats) || jsonb_build_object(
      'total_assessors', (SELECT count(*) FROM assessors a JOIN users u ON u.id = a.user_id
        WHERE u.created_at IS NULL OR u.created_at < bounds.upload_end),
      'active_projects', (SELECT count(*) FROM audit_projects p WHERE p.status = 'active'
        AND (p.start_date IS NULL OR p.start_date <= bounds.end_day)
        AND (p.end_date IS NULL OR p.end_date >= bounds.start_day))),
    'daily', coalesce((SELECT jsonb_agg(to_jsonb(d) ORDER BY day) FROM daily d), '[]'),
    'performance', coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY completed DESC, total DESC, name, id) FROM performance p), '[]'),
    'payment_totals', coalesce((SELECT jsonb_agg(to_jsonb(t) ORDER BY currency) FROM payment_totals t), '[]'),
    'monthly', coalesce((SELECT jsonb_agg(to_jsonb(m) ORDER BY month, currency) FROM monthly m), '[]'),
    'recent_uploads', coalesce((SELECT jsonb_agg(to_jsonb(u) ORDER BY uploaded_at DESC, id) FROM uploads u), '[]'),
    'recent_payments', coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY day DESC, id) FROM recent_payments p), '[]')
) FROM stats CROSS JOIN bounds
""")
