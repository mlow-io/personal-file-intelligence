# M10 public document-workflow fixtures

`document-workflow.v1.json` is a no-network, no-private-data acceptance corpus
definition.  The test materializes its three deliberately small inputs:

- native text, exercised by the built-in hash-bound extractor;
- a scanned-image stand-in, exercised through a local command-provider result
  contract; and
- a long mixed-content text document, used to prove summaries remain bounded
  rather than injecting document bodies into agent context.

The OCR stand-in does not benchmark Apple Vision or claim OCR quality.  It
exercises the same provider-to-engine contract, source identity binding, and
ledger persistence path on every test host.  Apple Vision compilation and
device-quality evaluation remain separate M10 gates.
