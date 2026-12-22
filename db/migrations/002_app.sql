-- What the running app needs on top: the inbox, delivery state, photos and row level security.
alter table requests
  add column preferred_time text,                   -- asked for separately, or the model forgets it
  add column viewer_key text,                       -- who to count for the daily limit
  add column needs_person boolean not null default false,  -- waiting for staff; any staff action clears it
  add column created_at timestamptz not null default now();
alter table messages
  add column held_reason text,                      -- set = staff only, never shown or sent to the customer
  add column processed_at timestamptz;              -- customer messages: null = still in the inbox
alter table outbox
  add column message_id bigint references messages(id),  -- for template 'message'
  add column last_error text,
  add column last_attempt_at timestamptz,
  add column simulated boolean not null default false;

create table attachments (
  id bigint generated always as identity primary key,
  message_id bigint not null references messages(id),
  mime text not null,
  data bytea not null
);

grant update (preferred_time) on requests to ai_agent;

create index on requests (channel, customer_ref);
create index on requests (viewer_key);
create index on messages (request_id);
create index on messages (id) where sender = 'customer' and processed_at is null;
create index on outbox (id) where sent_at is null;
create index on attachments (message_id);

-- Without this, a job the contractor has accepted could only be cancelled by confirming it first,
-- which would send the customer a confirmation for a job that is not happening.
insert into allowed_transitions values ('contractor_accepted','cancelled');

-- Row level security: the server names one request per transaction, and the AI account can
-- touch only that one, writing only as 'ai'. Tables without a policy are closed to it.
alter table requests enable row level security;
alter table messages enable row level security;
alter table outbox enable row level security;
alter table audit_log enable row level security;
alter table allowed_transitions enable row level security;
alter table attachments enable row level security;

create policy ai_requests_read on requests for select to ai_agent
  using (id = nullif(current_setting('app.request_id', true), '')::bigint);
create policy ai_requests_write on requests for update to ai_agent
  using (id = nullif(current_setting('app.request_id', true), '')::bigint);
create policy ai_messages_read on messages for select to ai_agent
  using (request_id = nullif(current_setting('app.request_id', true), '')::bigint);
create policy ai_messages_write on messages for insert to ai_agent
  with check (sender = 'ai' and request_id = nullif(current_setting('app.request_id', true), '')::bigint);

-- Lets a non-superuser owner (Supabase) switch to the AI account.
do $$ begin execute format('grant ai_agent to %I', current_user); end $$;
