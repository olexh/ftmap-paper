# Shortlist sensitivity

Use [A’s original run](PROTOCOL.md) with 24 candidates per column as the
reference. Keep the same 16 files, 19 annotations, code and model deployment.

- At **12 and 48**, reuse A’s structure, split and edge responses. Rerun
  binding, repair and validation.
- At **24**, replay all of A’s saved responses with generation disabled.
  Plans, final structures and scores must match.

Check that the shared decisions agree. Report candidate availability, final
scores and prompt volumes. Failed sources score zero. This exploratory check
leaves the default and the 18 planned comparisons unchanged.

[Run the checks](../REPRODUCING.md#sensitivity-and-strict-replay) · [See the results](../evidence/sensitivity)
