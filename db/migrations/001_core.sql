-- The heart of the demo: a request can only move along allowed_transitions, only the trigger below queues a
-- booking confirmation, and the AI's account cannot write the columns that matter.
create table requests (
  id bigint generated always as identity primary key,
  channel text not null check (channel in ('web','whatsapp','sms')),
  customer_ref text not null,
  category text,
  address text,
  details text,
  is_emergency boolean not null default false,
  human_takeover boolean not null default false,
  quote_cents bigint check (quote_cents > 0),
  contractor text,
  status text not null default 'requested'
);

create table messages (
  id bigint generated always as identity primary key,
  request_id bigint references requests(id),
  provider_id text unique,        -- WhatsApp/Twilio message id, stops double processing
  sender text not null check (sender in ('customer','ai','staff','system')),
  body text not null,
  created_at timestamptz not null default now()
);

create table outbox (
  id bigint generated always as identity primary key,
  request_id bigint not null references requests(id),
  template text not null,
  sent_at timestamptz,
  attempts int not null default 0
);

create table audit_log (
  id bigint generated always as identity primary key,
  request_id bigint not null,
  actor text not null,
  old_status text,
  new_status text not null,
  at timestamptz not null default now()
);

create table allowed_transitions (
  from_status text, to_status text, primary key (from_status, to_status)
);
insert into allowed_transitions values
  ('requested','quoted'), ('quoted','approved'), ('approved','contractor_accepted'),
  ('contractor_accepted','confirmed'), ('confirmed','completed'), ('completed','paid'),
  ('completed','disputed'), ('requested','cancelled'), ('quoted','cancelled'),
  ('approved','cancelled'), ('confirmed','cancelled');

create function guard_status() returns trigger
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
  if new.status = 'confirmed' and new.contractor is null then
    raise exception 'contractor is missing';
  end if;
  -- nullif: on a pooled connection the setting reads '' (not null) after an earlier
  -- transaction used it, so coalesce alone would log an empty actor.
  insert into audit_log (request_id, actor, old_status, new_status)
  values (new.id, coalesce(nullif(current_setting('app.actor', true), ''), 'unknown'), old.status, new.status);
  if new.status = 'confirmed' then
    insert into outbox (request_id, template) values (new.id, 'booking_confirmed');
  end if;
  return new;
end $$;

create trigger requests_guard before update on requests
for each row execute function guard_status();

-- The AI's account: reads, and edits only the descriptive columns.
-- Roles belong to the whole server, so creating one twice must not fail.
do $$ begin
  create role ai_agent nologin;
exception when duplicate_object or unique_violation then null;
end $$;
grant usage on schema public to ai_agent;
grant select on requests, messages to ai_agent;
grant update (category, address, details, is_emergency, human_takeover) on requests to ai_agent;
grant insert on messages to ai_agent;
