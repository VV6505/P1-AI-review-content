-- Run after only the runner_start_gate migration in an isolated PostgreSQL database.
begin;
do $$
begin
  if not (public.try_acquire_runner_start('first')->>'acquired')::boolean then
    raise exception 'first caller should acquire';
  end if;
  if (public.try_acquire_runner_start('second')->>'acquired')::boolean then
    raise exception 'second caller should be denied';
  end if;
  if (public.try_acquire_runner_start('first')->>'acquired')::boolean then
    raise exception 'same caller retry should also be denied';
  end if;
  update public.runner_start_gate set expires_at = clock_timestamp() - interval '1 second';
  if not (public.try_acquire_runner_start('third')->>'acquired')::boolean then
    raise exception 'expired lease should be reusable';
  end if;
  if has_function_privilege('anon', 'public.try_acquire_runner_start(text)', 'execute') then
    raise exception 'anon must not call gate';
  end if;
  if has_function_privilege('authenticated', 'public.try_acquire_runner_start(text)', 'execute') then
    raise exception 'authenticated must not call gate';
  end if;
  if not has_function_privilege('service_role', 'public.try_acquire_runner_start(text)', 'execute') then
    raise exception 'service_role must call gate';
  end if;
  if has_table_privilege('service_role', 'public.runner_start_gate', 'update') then
    raise exception 'service_role must use RPC, not overwrite the lock';
  end if;
  begin
    perform public.try_acquire_runner_start('');
    raise exception 'empty execution id accepted';
  exception when invalid_parameter_value then null;
  end;
end $$;
select 'RUNNER GATE OK' as result;
rollback;
