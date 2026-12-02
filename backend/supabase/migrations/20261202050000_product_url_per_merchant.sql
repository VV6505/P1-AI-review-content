-- Each merchant owns its own product record for a normalized website URL.
-- Existing records and ownership policies remain valid.
begin;

alter table public.products
  add constraint products_merchant_website_url_key unique (merchant_id, website_url);

alter table public.products
  drop constraint products_website_url_key;

commit;
