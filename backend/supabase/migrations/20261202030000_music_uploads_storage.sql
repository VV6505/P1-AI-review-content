-- Private uploads are written and read by the worker after product ownership checks.
insert into storage.buckets (id, name, public, file_size_limit)
values ('music-uploads', 'music-uploads', false, 26214400)
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit;
