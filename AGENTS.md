# FOD Prometheus project rules

## Independent versioning

FOD Prometheus uses independent Semantic Versioning (MAJOR.MINOR.PATCH).

Exporter versions must not mirror FOD versions.

Compatibility with FOD releases must be documented separately and supported by validation evidence.

A new FOD release does not automatically require a new exporter release.

Prefer minimal, evidence-based fixes. Do not introduce new functionality or architectural changes without explicit approval.

## Distributed deployment assumption

FOD is designed primarily for distributed, multi-host deployments. Never assume
that PostgreSQL, FOD clients, installers, exporters and Prometheus run on the
same machine. Single-host deployments are a supported special case, not an
architectural prerequisite. Use explicitly configured network endpoints and
credentials; do not assume localhost, a shared Docker network, local container
access or shared filesystem paths across hosts. Validate remote connectivity
and component independence where relevant. PostgreSQL remains the logical
authority for shared filesystem correctness. Do not introduce new functionality
solely to enforce this rule; apply it to the task at hand.

## Living dependency graph

Maintain a versioned dependency graph appropriate to this repository. Before changing code, inspect affected callers, callees, shared state, external interfaces, transactions and lock ordering where applicable. Update affected nodes, edges and validation evidence in the same change; record the source revision and distinguish VERIFIED_CODE, VERIFIED_TEST, UNVERIFIED, FAILED and STALE. Review the complete parent-to-commit diff and graph impact after committing. Keep cross-repository interfaces explicit. Use docs/architecture/function-graph/ or an existing equivalent; initialize unknown areas as unverified, never invent edges. Respect existing versioning, validation, privacy and publication rules; public repositories must not expose private implementation details. The graph does not replace tests. If local evidence or graph synchronization is unavailable, report it explicitly.
