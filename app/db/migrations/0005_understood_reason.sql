-- What the LLM made of a reason code that is not one of ours (SD-58): a reason code of ours, NOT_FIXABLE
-- or UNKNOWN. Null when the code itself is known, or before first contact.
ALTER TABLE conversation ADD COLUMN understood_reason text;
-- The TMS accepts any text as the preferred language. It is kept as sent, and read at first contact.
ALTER TABLE customer_contact DROP CONSTRAINT customer_contact_preferred_language_check;
