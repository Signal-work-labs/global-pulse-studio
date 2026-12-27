# Public welcome search indexing (reviewed rollout)

The application deliberately serves only six fixed public paths with GET/HEAD:
the welcome page, three synthetic demonstration images, robots.txt and sitemap.xml.
No user session is resolved for these requests; the workspace, APIs, OpenAPI and
unknown paths remain behind the existing login middleware and non-public responses
carry `X-Robots-Tag: noindex, nofollow`. The sitemap lists only the public welcome
page. Never expose the private dashboard or mount a directory publicly.

**Production edge caveat:** Quantara's Caddy imports untracked site fragments;
Pulse's deployed host fragment currently has a host-wide
`X-Robots-Tag "noindex, nofollow"` in its security header block. This blocks the
welcome page even when its HTML says index/follow. The app change alone will not
remove an edge response header. Do not remove the host-wide line without
replacing it with an exact private-response matcher.

After the app candidate passes the normal image/security checks and is deployed,
review the live host fragment with the authorized operator. Preserve every
unrelated header, TLS, proxy, access rule and upstream. Back up the original
fragment privately (do not commit/publish the live file). In the host's existing
`header { ... }` block, remove **only** the line setting `X-Robots-Tag`.
At host scope, add:

```caddyfile
@private_index {
	not {
		method GET HEAD
		path /welcome/ /welcome/research.jpg /welcome/script.jpg /welcome/timeline.jpg /robots.txt /sitemap.xml
	}
}
header @private_index X-Robots-Tag "noindex, nofollow"
```

This is a negated matcher set: if and only if both the method and exact path
match the public static allowlist does the edge omit the blanket directive.
No other routing or access decision changes; the backend remains authoritative
for authentication. Do not use `/welcome/*` or a global header removal. The
snippet has been parsed successfully with the deployed Caddy version using
synthetic stdin configuration without altering the real host.

## Validate before any reload

1. In a protected local directory, back up the exact existing fragment and
   preserve its mode/ownership; edit only the directive described above.
2. Run `docker exec quantara-caddy caddy validate --config /etc/caddy/Caddyfile`.
   If it fails, restore the original fragment and stop. Do not reload.
3. Only after approval, `docker exec quantara-caddy caddy reload --config /etc/caddy/Caddyfile`.
4. Check the public and private responses through live HTTPS (no account or
   session data needed):

```sh
origin=https://pulse.signalworklabs.dev
for path in /welcome/ /welcome/research.jpg /welcome/script.jpg /welcome/timeline.jpg /robots.txt /sitemap.xml; do
  curl -fsSI "$origin$path" || exit 1
done
curl -fsS "$origin/robots.txt"
curl -fsS "$origin/sitemap.xml"
curl -sS -D - -o /dev/null -H 'Accept: text/html' "$origin/"
curl -sS -D - -o /dev/null "$origin/api/projects"
curl -sS -D - -o /dev/null "$origin/welcome/private.jpg"
curl -sS -D - -o /dev/null "$origin/api/auth/login"
```

Expect the six public responses to be 200 with no noindex header, correct
media types and no Set-Cookie. robots.txt and sitemap.xml must match the
checked-in bytes; sitemap contains exactly the welcome URL. Private root
redirects to login for HTML, protected API and unknown public image return
401, and all private responses retain noindex. Verify a signed-in session
is still functioning via the normal private login workflow, without recording
or exporting user data. If any check fails, restore the private backup,
validate and reload the original Caddy config; keep the private noindex
policy. Never weaken the auth wall to achieve SEO.

After confirming the welcome page is reachable from the studio's public
Pulse product page, submit the changed sitemap in Search Console and request
indexing of /welcome/ once. Search ranking and Google-selected canonical depend
on crawling; this procedure does not assert indexing or promise a position.
