-- "Contractor accepted" and "confirmed" need a contractor somebody can read. A name made of spaces used to
-- count as one, and a job marked as accepted with no contractor could never be given one.
create function is_blank(value text) returns boolean
language sql immutable set search_path = pg_catalog as $$
  -- spaces of every kind, and characters that take no space at all
  select value is null
      or value !~ '[^[:space:]\u0085\u00a0\u00ad\u1680\u180e\u2000-\u200f\u2028-\u202f\u205f-\u2064\u3000\ufeff]'
$$;

-- Repair what older versions let through. The trigger is off because this is not a step of the job.
alter table requests disable trigger requests_guard;
update requests set contractor = null where contractor is not null and is_blank(contractor);
with stuck as (
  update requests set status = 'approved'
  where status = 'contractor_accepted' and contractor is null returning id
)
insert into audit_log (request_id, actor, old_status, new_status)
select id, 'database upgrade', 'contractor_accepted', 'approved' from stuck;
alter table requests enable trigger requests_guard;

alter table requests add constraint contractor_is_readable check (contractor is null or not is_blank(contractor));

-- Counts what staff did, so an AI answer that was being written meanwhile can be dropped.
alter table requests add column staff_actions integer not null default 0;

create or replace function guard_status() returns trigger
language plpgsql security definer set search_path = public, pg_temp as $$
begin
  if new.status = old.status then return new; end if;
  if not exists (select 1 from allowed_transitions
                 where from_status = old.status and to_status = new.status) then
    raise exception 'illegal transition % -> %', old.status, new.status;
  end if;
  if new.status = 'quoted' and new.quote_cents is null then
    raise exception 'quote is missing';
  end if;
  if new.status in ('contractor_accepted', 'confirmed') and is_blank(new.contractor) then
    raise exception 'contractor is missing';
  end if;
  insert into audit_log (request_id, actor, old_status, new_status)
  values (new.id, coalesce(nullif(current_setting('app.actor', true), ''), 'unknown'), old.status, new.status);
  if new.status = 'confirmed' then
    insert into outbox (request_id, template) values (new.id, 'booking_confirmed');
  end if;
  return new;
end $$;
