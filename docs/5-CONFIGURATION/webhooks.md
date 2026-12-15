# Outgoing Webhooks

A webhook tells another service (n8n, Zapier, Make, Home Assistant, your own script) when something happens in Open Notebook, by sending it a signed `POST` request. Set them up in **Settings → Webhooks**.

---

## Events

| Event | Sent when | `data` holds |
|-------|-----------|--------------|
| `source.added` | A source is added (UI, API, feeds, deep research) | `source_id`, `notebook_ids`, `title` |
| `source.processed` | A source finished processing | `source_id`, `title`, `notebook_ids` |
| `note.created` | A note is created (by you or by a feature) | `note_id`, `title`, `type` |
| `artifact.ready` | A Studio artifact finished generating | `artifact_id`, `notebook_id`, `title` |
| `podcast.ready` | A podcast episode is ready | `episode_id`, `name` |
| `briefing.ready` | A scheduled briefing was written | `briefing_id`, `notebook_id`, `note_id`, `items` |
| `research.finished` | A deep research run or a scheduled research run finished | `research_run_id` or `schedule_id`, `notebook_id`, `note_id`, … |
| `webhook.test` | You clicked **Test** | `message`, `webhook` |

Events carry ids and titles, not the content of your sources and notes; fetch what you need through the [API](../7-DEVELOPMENT/api-reference.md).

**A webhook only hears about what its creator can read.** With user accounts, an event about a notebook, source, note, artifact or episode goes to a webhook only while the account that created the webhook can read that notebook; an event about nothing in particular goes only to webhooks made by an admin. If the creator is disabled or deleted, queued deliveries are marked failed ("The webhook's creator can no longer read this."). Webhooks made before accounts existed count as made by an admin ([ADR-045](../7-DEVELOPMENT/decisions/ADR-045-jobs-and-bots-act-as-a-user.md)).

## Add a webhook

1. **Settings → Webhooks → Add webhook**.
2. Enter a name, the receiver's URL and tick the events.
3. Copy the **signing secret** shown after saving. It is shown only once; **Rotate secret** issues a new one (and changing the URL always does).
4. Click **Test** to send a `webhook.test` event and see the receiver's answer.

The address must be on the public internet. To call a service on this machine or your network (a local n8n or Home Assistant), the operator sets `OPEN_NOTEBOOK_WEBHOOKS_ALLOW_PRIVATE=true`.

## The request

```http
POST /your/path HTTP/1.1
Content-Type: application/json
X-OpenNotebook-Event: note.created
X-OpenNotebook-Delivery: 2b1f0c1e-7f9a-4a51-9a8e-2f6d5b0c9a11
X-OpenNotebook-Timestamp: 1767225600
X-OpenNotebook-Signature: sha256=5d1c…

{"id":"2b1f0c1e-…","event":"note.created","created":"2026-01-01T00:00:00+00:00","data":{"note_id":"note:abc","title":"…","type":"ai"}}
```

The signature is the hex HMAC-SHA256 of `<timestamp>.<raw body>` with the signing secret. To verify it:

```python
import hashlib, hmac, time

def verify(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    if abs(time.time() - int(timestamp)) > 300:  # reject old or replayed requests
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
```

Use the raw request body, before any JSON parsing. `X-OpenNotebook-Delivery` is the same on every retry of one event, so a receiver can ignore duplicates.

## Retries and the log

A `2xx` answer counts as delivered. A `5xx`, `408` or `429` answer, a timeout or a network error is retried after 10 seconds, 1 minute and 5 minutes (four attempts); any other answer (`400`, `404`, …) is not retried. Each attempt has 10 seconds, redirects are not followed and at most 64 KB of the answer is read.

**Deliveries** shows the latest 200 deliveries of a webhook with each attempt's status code, error and duration. Deliveries run in the worker; without it they stay queued.

Every delivery is recorded in the [privacy ledger](privacy.md). In **local-only mode** deliveries to public addresses are refused and logged as failed.
