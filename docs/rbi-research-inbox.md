# Connect the RBI research inbox
This connector is opt-in and does not automatically create stories, alter the Slack digest, or mark facts verified.

1. Configure the Studio with `GPS_RBI_INBOX_OWNER_EMAIL` set to the exact allowed sign-in that should review the inbox. Generate a random URL-safe service token of at least 43 characters. Only its SHA-256 hex digest belongs in the Studio's `GPS_RBI_INBOX_TOKEN_SHA256` environment variable. Store the original in n8n as a dedicated **Header Auth** credential: header name `Authorization`, value `Bearer <token>`. Do not use an OAuth session, a Slack credential, or paste this token into a node body. Rotate by updating the Studio digest and the corresponding n8n credential together.
2. Separately branch from the RBI **Research queue** output. Do not replace the Slack path. Add an n8n **Code** node like:
   ```js
   if (!$('Daily at 08:15 IST').isExecuted || $execution.mode === 'test') return [];
   const queue = $input.first().json.queue ?? [];
   const leads = queue.flatMap(item => (item.links ?? []).map(link => ({
     title: link.title || item.headline,
     url: link.url,
     source: link.source,
     published_at: link.published_at ?? null,
     publisher_date: link.publisher_date ?? null,
   }))).slice(0, 50);
   return leads.length ? [{ json: { leads } }] : [];
   ```
3. Connect an HTTP Request node: **POST** `https://pulse.signalworklabs.dev/api/research-inbox/rbi/ingest`, **JSON body** expression `{{ $json }}`, **Header Auth** as above. Enable no automatic redirects to other hosts. If an external proxy intercepts this route, verify a narrow authenticated service path through that proxy before enabling the node. Do not disable login for Studio or open its browser inbox. POSTs return HTTP 201 for new rows and HTTP 200 on repeats, with counts only.
4. The owner opens **Discover → RBI research inbox**, opens the original RBI link, and marks it reviewed. Review is not verification; the mark is reversible and duplicate deliveries do not change it.

Only the canonical RBI press-release and notification URL shapes are admitted. Studio does not fetch supplied URLs. An offset-aware date is optional; if the feed supplies no timezone, the original publisher string remains visible and no timestamp is invented. Max 50 leads and 64 KiB per request, 5,000 entries per inbox. Browser review requires owner's Studio session; the machine token cannot read or review anything. No private projects, documents, or Slack details should be included in the batch.
