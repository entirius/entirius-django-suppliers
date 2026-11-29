# Changelog

## 2.1.1 — 2026-11-29

- Changed: a retention of 0 days keeps everything. `prune_older_than` of the integration event and change log services
  used to delete every row (events: every non-critical row) for 0 and raise `ValueError` for a negative value; now 0
  or a negative value deletes nothing and returns 0, so a retention setting of 0 (or
  `prune_supplier_change_logs --days 0`) turns pruning off instead of wiping the table. The two prune commands then
  print that pruning is off, and a negative `--days` on the command line is still an error. Emptying a table on
  purpose now needs another route (a direct delete in the shell or SQL).
- Image and feed downloads check the host of every redirect (at most 3, http/https only) and stop at the size limit
  while reading (`SUPPLIER_MAX_IMAGE_BYTES`, `SUPPLIER_MAX_FEED_BYTES`); a declared `Content-Length` over the limit is
  refused before the body is read. A feed or image URL that redirects to a private address, or through more than 3
  redirects, now fails like an unreachable URL. `SUPPLIER_BLOCK_PRIVATE_HOSTS = False` keeps working as before.
- URL guard refuses every non-public address: an address counts as internal unless the `ipaddress` stdlib marks it
  globally reachable (shared address space `100.64.0.0/10` included), an IPv4-mapped IPv6 address is judged by its
  IPv4 address, and an address that does not parse is refused. `SUPPLIER_BLOCK_PRIVATE_HOSTS` works as before.

## 2.1.0 — 2026-10-12

- Access: the module declares its own access areas on its AppConfig and its admin views (copied from the
  entirius-django-access defaults; behaviour unchanged).
- Docs: neutral supplier name in examples.

### Security

- `POST suppliers/<idx>/feeds/<idx>/test/` needs the write level of `suppliers.sources` (it was mapped to read, so
  a read-only role could fetch a supplier feed with the stored credentials), and its `limit` is capped at 10
  (1 to 10, default 10; a value outside answers 400).

## 2.0.0 — 2026-07-11

- Initial public release: supplier registry, feed-driven import pipeline
  with mapping value modifiers, review workflow with per-field audit log,
  auto EAN matching, preferred-supplier strategy, and one-time push to PIM
  with cyclic delta refresh.
- Connector contract via `supplier_connectors` entry points.
- Optional QMS integration behind the `[qms]` extra.
- Migrations squashed into a single initial migration for the Entirius epoch.
