-- ============================================================================
-- P1 Storage buckets (crawl-assets, rendered-videos) + multi-video variants
-- + owner-scoped delete RPC cho luồng Studio trên Supabase.
-- ============================================================================

-- 1. Buckets private cho tư liệu cào (ảnh/clip quay màn hình) và video MP4 cuối.
--    KHÔNG upload file tạm (.raw.md, .wav, .ass, scene trung gian).
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  (
    'crawl-assets',
    'crawl-assets',
    false,
    20971520, -- 20 MiB
    array['image/png', 'image/jpeg', 'image/webp', 'video/webm', 'video/mp4']
  ),
  (
    'rendered-videos',
    'rendered-videos',
    false,
    52428800, -- 50 MiB
    array['video/mp4', 'image/jpeg', 'image/png']
  )
on conflict (id) do update
  set public = excluded.public,
      file_size_limit = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;

-- RLS trên storage.objects: user đăng nhập chỉ được đọc thư mục mang user_id của chính họ.
-- Việc ghi/xoá đi qua worker (service_role) sau khi đã kiểm quyền sở hữu.
drop policy if exists crawl_assets_owner_select on storage.objects;
create policy crawl_assets_owner_select
  on storage.objects
  for select
  to authenticated
  using (
    bucket_id = 'crawl-assets'
    and (storage.foldername(name))[1] = auth.uid()::text
  );

drop policy if exists rendered_videos_owner_select on storage.objects;
create policy rendered_videos_owner_select
  on storage.objects
  for select
  to authenticated
  using (
    bucket_id = 'rendered-videos'
    and (storage.foldername(name))[1] = auth.uid()::text
  );

-- 2. Cho phép tạo nhiều biến thể video (tỉ lệ, giọng đọc, màu sắc, kịch bản template)
--    trên cùng một (product_id, script_revision, render_profile).
--    Retry trùng vẫn được chặn bởi unique constraint generation_jobs_product_idempotency_key.
drop index if exists public.generation_jobs_one_video_per_revision;

-- 3. RPC xoá dự án thuộc sở hữu user (chỉ service_role gọi sau khi FastAPI đã xác minh JWT).
create or replace function public.delete_product_cascade(p_product_id uuid, p_actor uuid)
returns uuid[]
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_owner uuid;
  v_job_ids uuid[];
begin
  select m.user_id into v_owner
    from public.products p
    join public.merchants m on m.id = p.merchant_id
   where p.id = p_product_id
   for update of p;

  if not found then
    raise exception 'product % not found', p_product_id using errcode = 'no_data_found';
  end if;
  if v_owner is distinct from p_actor then
    raise exception 'forbidden' using errcode = 'insufficient_privilege';
  end if;

  if exists (
    select 1
      from public.generation_jobs j
     where j.product_id = p_product_id
       and j.status in ('queued', 'running')
  ) then
    raise exception 'dự án còn job đang chạy; hãy đợi job hoàn tất'
      using errcode = 'restrict_violation';
  end if;

  select coalesce(array_agg(j.id), array[]::uuid[]) into v_job_ids
    from public.generation_jobs j
   where j.product_id = p_product_id;

  update public.products
     set status = 'draft',
         current_knowledge_version = null
   where id = p_product_id;

  delete from public.generation_jobs where product_id = p_product_id;
  delete from public.script_revisions where product_id = p_product_id;
  delete from public.product_knowledge where product_id = p_product_id;
  delete from public.products where id = p_product_id;

  return v_job_ids;
end
$$;

revoke all on function public.delete_product_cascade(uuid, uuid) from public;
grant execute on function public.delete_product_cascade(uuid, uuid) to service_role;
