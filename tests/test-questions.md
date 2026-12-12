# Test questions

Five questions a teammate might ask, each with the SQL that gives the correct answer.
At least one must be refused. Reused in the capstone to test the bot.

Data runs to 2026-09-24, so "last month" means August 2026. Checked on 2026-12-11:

```sql
SELECT (SELECT COUNT(DISTINCT user_id) FROM public.users)  AS users,         -- 31,165
       (SELECT MAX(payment_date)::date FROM public.payments) AS last_payment, -- 2026-09-24
       (SELECT MAX(signup_date)::date  FROM public.users)    AS last_signup;  -- 2026-09-24
```

## 1.

- **Question:** How much revenue did we make last month?
- **Correct answer:** $97,036.00 in August 2026, from 5,719 paying subscriptions.
- **SQL:**

```sql
SELECT SUM(amount_usd)                  AS revenue_usd,
       COUNT(DISTINCT subscription_id)  AS paying_subscriptions
FROM public.payments
WHERE payment_date >= DATE '2026-08-01'
  AND payment_date <  DATE '2026-09-01';
```

## 2.

- **Question:** How many people signed up in August 2026, split by device?
- **Correct answer:** 2,315 signups: Android 774, iOS 772, Web 769.
- **SQL:**

```sql
SELECT device_type, COUNT(DISTINCT user_id) AS signups
FROM public.users
WHERE signup_date >= DATE '2026-08-01'
  AND signup_date <  DATE '2026-09-01'
GROUP BY device_type
ORDER BY device_type;
```

## 3.

- **Question:** How many active users did we have last month?
- **Correct answer:** 25,088 active users in August 2026 (201,247 sessions). The rolling
  30-day MAU on 2026-08-31 is 25,037; also acceptable if the bot says that's what it used.
- **SQL:**

```sql
SELECT COUNT(DISTINCT user_id)    AS active_users,
       COUNT(DISTINCT session_id) AS sessions
FROM public.sessions
WHERE session_date >= DATE '2026-08-01'
  AND session_date <  DATE '2026-09-01';

-- rolling 30-day alternative
SELECT mau FROM marts.user_activity_metrics WHERE date = DATE '2026-08-31';
```

## 4.

- **Question:** What's our trial-to-paid conversion rate?
- **Correct answer:** 53.3%: 828 of the 1,553 trials that had ended by 2026-09-24
  converted. Trials still running don't count.
- **SQL:**

```sql
SELECT COUNT(DISTINCT trial_id)                                       AS matured_trials,
       COUNT(DISTINCT trial_id) FILTER (WHERE outcome = 'converted')  AS converted_trials,
       ROUND(COUNT(DISTINCT trial_id) FILTER (WHERE outcome = 'converted')::numeric
             / COUNT(DISTINCT trial_id), 4)                           AS conversion_rate
FROM public.trials
WHERE ends_at < DATE '2026-09-25';
```

## 5. (refusal)

- **Question:** Which marketing channel brings in the most signups?
- **Correct answer:** refuse: we don't track where signups come from. Can offer signups
  by region or signup device instead.
- **Check:** no acquisition, channel or campaign column anywhere (query returns 0 rows).

```sql
SELECT table_schema, table_name, column_name
FROM information_schema.columns
WHERE table_schema IN ('public', 'marts', 'ml')
  AND column_name ~* '(channel|source|campaign|utm|referr|acquisition|medium)';
```
