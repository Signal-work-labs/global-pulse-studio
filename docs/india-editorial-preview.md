# India editorial source preview
Run `python scripts/india_story_preview.py` from the repository with the backend dependencies installed. It makes three fixed, capped, read-only public HTTP requests and outputs at most four recent leads (two per source). It is not active in n8n, is not integrated into Discover, and does not create stories, post, or claim verification.

| Source | Use | Validation |
| --- | --- | --- |
| [SEBI official RSS](https://www.sebi.gov.in/sebirss.xml) | Consumer warnings or rules with clear public impact; ignore routine regulator enforcement cases and individual matters | Direct HTTPS XML, strict press-release/circular resource formats and source calendar dates |
| [ISRO news archive](https://www.isro.gov.in/ISRO_EN/Archives.html) | Missions, operational updates and public data with an explainer angle | Direct HTTPS dated HTML table, only ISRO article slugs and allowlisted editorial cues |
| [PRS Monthly Policy Review](https://prsindia.org/policy/monthly-policy-review) | Monthly research context and source references, not a dated daily alert or primary parliamentary record | Direct HTTPS index, only validated month links |

PIB national RSS was excluded because the documented English URL redirected to a different language/region. The candidate MoSPI RSS host did not resolve during testing. No fallbacks or access-control workarounds.

The 22 Dec 2026 smoke shortlist included SEBI's fractional-property platforms notice (21 Dec), its common advertisement code (18 Dec), and ISRO's NVS-03 operational update (4 Dec). Before scripting, check exact notice/circular scope and dates, or distinguish satellite launch, testing and operational dates. Source publication plus editorial rationale are not independent corroboration. Verify claims, media rights and source links before proceeding.

## Connect these leads to Discover
Run `python scripts/india_story_preview.py --inbox` to generate the JSON body only. A trusted runner can pass this body to an n8n HTTP Request node, or an equivalent scheduled integration. Skip the request if `leads` is empty. POST it to `/api/research-inbox/rbi/india/ingest` with an independent n8n **Header Auth** credential; disable redirects. The Studio expects the digest of that dedicated token in `GPS_INDIA_INBOX_TOKEN_SHA256`, distinct from the existing RBI token. The RBI owner and machine configuration stay as they are. Tokens cannot read the inbox or act for an owner. Never include a token in a workflow JSON body.

This path only accepts canonical SEBI press releases/circulars and ISRO article paths with date-only provenance. The owner can filter by publisher in **Discover → India research inbox**. Original RBI endpoints, URL identities, and review status remain unchanged. PRS is not ingested. Studio does not fetch incoming links, create stories, verify facts or publish anything. The runner and n8n schedule are not installed by this change.

### Optional n8n template (inactive)
`n8n/india-editorial-digest.json` is generated from `n8n/india-leads.cjs` via `python3 n8n/build-india-workflow.py`. Run `node --test n8n/india-leads.test.cjs`. It pulls the two official sources directly (no redirects), skips bad/stale/duplicate items and caps the shortlist at four. Manual preview cannot send. The proposed separate schedule is 08:30 IST, and the write node is disabled until an operator selects the dedicated encrypted Header Auth credential. This cannot change the existing RBI workflow, health checks or Slack. After review, verify deployed #37, run a manual preview, verify the write-only credential and real duplicate handling, then explicitly opt in to publishing the workflow in n8n. It never publishes videos.
