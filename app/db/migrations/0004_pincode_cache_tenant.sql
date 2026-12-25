-- Pincode answers are cached per TMS tenant: serviceability may differ between keys (domain-1, resolved).
-- Old rows have no tenant; they are only a 24 h cache, so they are dropped.
DELETE FROM pincode_cache;
ALTER TABLE pincode_cache DROP CONSTRAINT pincode_cache_pkey;
ALTER TABLE pincode_cache ADD COLUMN tenant_ref text NOT NULL;
ALTER TABLE pincode_cache ADD PRIMARY KEY (tenant_ref, pincode);
