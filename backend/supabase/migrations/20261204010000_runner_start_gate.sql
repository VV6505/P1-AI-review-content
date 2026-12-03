-- A short shared lease for n8n dispatchers. Does not start Azure or call an AI API.
-- This narrows concurrent start attempts; it is not an exactly-once Azure guarantee.
begin;

create table public.runner_start_gate (
  name text primary key check (name = 'p1-runner'),
  execution_id text not null,
  expires_at timestamptz not null
);

alter table public.runner_start_gate enable row level security;
revoke all on public.runner_start_gate from public, anon, authenticated, service_role;

create function public.try_acquire_runner_start(p_execution_id text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  granted_until timestamptz;
begin
  if p_execution_id is null or char_length(btrim(p_execution_id)) not between 1 and 128 then
    raise exception 'invalid execution id' using errcode = '22023';
  end if;

  insert into public.runner_start_gate as gate (name, execution_id, expires_at)
    values ('p1-runner', p_execution_id, clock_timestamp() + interval '2 minutes')
    on conflict (name) do update
      set execution_id = excluded.execution_id,
          expires_at = clock_timestamp() + interval '2 minutes'
      where gate.expires_at <= clock_timestamp()
    returning expires_at into granted_until;

  -- A retry by the same execution is also denied until the lease expires.
  return jsonb_build_object('acquired', granted_until is not null);
end;
$$;

revoke all on function public.try_acquire_runner_start(text) from public, anon, authenticated;
grant execute on function public.try_acquire_runner_start(text) to service_role;

notify pgrst, 'reload schema';
commit;
