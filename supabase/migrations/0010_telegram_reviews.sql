-- The bot relays one decision for each card created by the requesting desktop instance.
-- No desktop task IDs, credentials or command arguments are accepted from Telegram.
create table public.tg_reviews (
  id uuid primary key,
  request_id bigint not null references public.tg_requests(id) on delete cascade,
  client_id uuid not null,
  linked_at timestamptz not null,
  preview text not null check (length(preview) between 1 and 3500),
  expires_at timestamptz not null default now() + interval '15 minutes',
  shown_at timestamptz,
  approved boolean,
  taken_at timestamptz,
  result text,
  sent_at timestamptz
);
create index tg_reviews_client on public.tg_reviews (client_id, expires_at) where taken_at is null;
create index tg_reviews_delivery on public.tg_reviews (expires_at) where shown_at is null or sent_at is null;
create index tg_reviews_request on public.tg_reviews (request_id);
alter table public.tg_reviews enable row level security;
revoke all on public.tg_reviews from public, anon, authenticated;

create function public.tg_review_publish(
  p_id bigint, p_client uuid, p_answer text, p_reviews jsonb, p_after uuid
) returns boolean language plpgsql security definer set search_path = public as $$
declare
  link_time timestamptz;
  answer_text text := left(coalesce(nullif(btrim(p_answer), ''), 'Ассистент ничего не ответил.'), 20000);
begin
  if auth.uid() is null or not public.is_active() then
    raise exception 'Аккаунт заблокирован или не найден.' using errcode = '42501';
  end if;
  if p_client is null or jsonb_typeof(p_reviews) is distinct from 'array'
     or jsonb_array_length(p_reviews) > 5 then
    raise exception 'Некорректные карточки.';
  end if;
  select l.linked_at into link_time from public.tg_requests q
    join public.tg_links l on l.owner_id = q.owner_id and l.chat_id = q.chat_id
    where q.id = p_id and q.owner_id = auth.uid() and q.created_at >= l.linked_at
    for update of q;
  if not found then return false; end if;
  if p_after is null then
    update public.tg_requests set status = 'answered', answer = answer_text, answered_at = now()
      where id = p_id and status = 'taken';
  else
    update public.tg_reviews set result = answer_text
      where id = p_after and request_id = p_id and client_id = p_client
        and linked_at = link_time and taken_at is not null and result is null;
  end if;
  if not found then
    -- If the write committed but its HTTP response was lost, retry the same card IDs.
    return jsonb_array_length(p_reviews) > 0 and not exists (
      select 1 from jsonb_to_recordset(p_reviews) as card(id uuid, preview text)
        where not exists (select 1 from public.tg_reviews v where v.id = card.id
          and v.request_id = p_id and v.client_id = p_client and v.linked_at = link_time
          and v.preview = card.preview and v.expires_at > now())
    );
  end if;
  insert into public.tg_reviews(id, request_id, client_id, linked_at, preview)
    select card.id, p_id, p_client, link_time, card.preview
    from jsonb_to_recordset(p_reviews) as card(id uuid, preview text);
  return true;
end $$;

create function public.tg_reviews_take(p_client uuid)
returns table(review_id uuid, approved boolean)
language plpgsql security definer set search_path = public as $$
begin
  if auth.uid() is null or not public.is_active() then
    raise exception 'Аккаунт заблокирован или не найден.' using errcode = '42501';
  end if;
  return query
    update public.tg_reviews a set taken_at = now() where a.id in (
      select v.id from public.tg_reviews v
        join public.tg_requests q on q.id = v.request_id
        join public.tg_links l on l.owner_id = q.owner_id and l.chat_id = q.chat_id
          and l.linked_at = v.linked_at
        where q.owner_id = auth.uid() and v.client_id = p_client and v.approved is not null
          and v.taken_at is null and v.expires_at > now()
        order by v.expires_at, v.id limit 5 for update of v skip locked
    ) returning a.id, a.approved;
end $$;

revoke execute on function public.tg_review_publish(bigint, uuid, text, jsonb, uuid),
  public.tg_reviews_take(uuid) from public, anon;
grant execute on function public.tg_review_publish(bigint, uuid, text, jsonb, uuid),
  public.tg_reviews_take(uuid) to authenticated;
