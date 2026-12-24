-- Costs in US dollars as a range (SD-49, DEV-031). cost_inr stays, unused, so nothing is destroyed.
ALTER TABLE cost_record
  ADD COLUMN cost_usd_low  numeric(14,8),
  ADD COLUMN cost_usd_high numeric(14,8),
  ADD CONSTRAINT cost_usd_range CHECK (
    (cost_usd_low IS NULL) = (cost_usd_high IS NULL) AND cost_usd_low <= cost_usd_high
  );

-- Price the calls already recorded from their stored token counts. The figures are the
-- deepseek-flash prices of 2026-12-24 (USD per million tokens: hit, miss, output).
WITH tokens AS (
  SELECT id,
         (units->>'input')::bigint AS input,
         (units->>'output')::bigint AS output,
         LEAST((units->>'cache_hit')::bigint, (units->>'input')::bigint) AS hit
  FROM cost_record
  WHERE component = 'llm' AND units->>'model' = 'deepseek-flash'
    AND units ?& ARRAY['input', 'output', 'cache_hit']
)
UPDATE cost_record r
SET cost_usd_low  = round((t.hit * 0.003 + (t.input - t.hit) * 0.15 + t.output * 0.60) / 1000000, 8),
    cost_usd_high = round((t.hit * 0.006 + (t.input - t.hit) * 0.30 + t.output * 1.20) / 1000000, 8)
FROM tokens t
WHERE r.id = t.id;
