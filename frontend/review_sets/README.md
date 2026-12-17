# Public review sets

Set `FOLIO_ENRICH_REVIEW_SETS_ENABLED=true` before starting the server to import
review sets and enable the review catalog, queue, and verdict exports. It
defaults to `false`. Previously imported jobs remain available by direct link
and use ordinary job controls while the switch is off.

Everything in this directory is publicly served and readable regardless of the
switch. Imported jobs and their verdicts are public, as are verdict exports
when enabled. Review-set verdict writes require reviewer access where configured.
