import { createClient } from 'npm:@supabase/supabase-js@2';

const cors = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': 'authorization, apikey, content-type',
};
const reply = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, 'Content-Type': 'application/json' } });

Deno.serve(async request => {
  if (request.method === 'OPTIONS') return new Response(null, { headers: cors });
  if (request.method !== 'POST') return reply(405, { error: 'Метод не поддерживается.' });
  if (!Deno.env.get('JARVIS_PROVIDER_KEY')) return reply(503, { error: 'Офлайн-доступ не настроен.' });

  const service = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!, {
    auth: { persistSession: false },
  });
  // Who is calling: the user's own access token, checked by Supabase Auth.
  const token = (request.headers.get('Authorization') ?? '').replace(/^Bearer\s+/i, '');
  const { data: caller } = await service.auth.getUser(token);
  if (!caller?.user) return reply(401, { error: 'Войдите в аккаунт.' });

  const { data: profile } = await service
    .from('profiles')
    .select('email, display_name, role, blocked')
    .eq('id', caller.user.id)
    .single();
  if (!profile || profile.blocked) return reply(403, { error: 'Аккаунт заблокирован или не найден.' });
  const { count } = await service
    .from('license_keys')
    .select('id', { count: 'exact', head: true })
    .eq('user_id', caller.user.id)
    .not('activated_at', 'is', null)
    .is('revoked_at', null);
  if (!count) return reply(403, { error: 'Нет активного ключа доступа.' });

  let body;
  try { body = await request.json(); } catch { return reply(400, {error: 'Invalid JSON'}); }
  if (body?.model !== 'claude-haiku-5-5' || !Array.isArray(body.messages))
    return reply(400, {error: 'Invalid request'});
  const response = await fetch('https://opencode.ai/inference/go/openai/v1/chat/completions', {
    method: 'POST', redirect: 'error',
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + Deno.env.get('JARVIS_PROVIDER_KEY'),
      'User-Agent': 'ArtistLeadFinder/0.13.7',
      'x-opencode-session': 'ses_alf_' + caller.user.id + '_' +
        (request.headers.get('x-opencode-session') ?? '').replace(/[^a-zA-Z0-9_]/g,'').slice(0,80),
    },
    body: JSON.stringify({model: body.model, messages: body.messages, tools: body.tools,
      max_tokens: body.max_tokens}),
  });
  if (!response.ok) return reply(response.status, {error: 'Provider request failed'});
  return new Response(response.body, {headers: {'Content-Type': 'application/json'}});
});
