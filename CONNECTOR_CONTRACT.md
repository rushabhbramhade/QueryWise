# QueryWise Connector Contract

## Purpose

Define one internal contract for database, SaaS API, warehouse, file and private-network connectors. The contract normalizes lifecycle, capabilities, metadata and errors without pretending every source is SQL-capable.

## Connector metadata

Each connector must declare:

- `connector_type` and `connector_version`
- provider / database / API version when available
- supported auth methods
- supported connection modes: `live_query`, `api_fetch`, `file_import`, `sync`, `private_agent`
- capabilities: `schema_discovery`, `relationships`, `sql_query`, `native_query`, `pagination`, `incremental_sync`, `cdc`, `dry_run`, `cancel_query`
- rate limits and concurrency guidance
- freshness semantics
- supported object types
- sensitive-field hints where provider metadata allows them

## Required operations

```python
class Connector:
    async def test_connection(self, config_ref) -> ConnectionTest: ...
    async def get_capabilities(self) -> ConnectorCapabilities: ...
    async def discover_objects(self, scope) -> list[DataObject]: ...
    async def get_object_schema(self, object_id) -> ObjectSchema: ...
    async def get_relationships(self, scope) -> list[Relationship]: ...
    async def execute_query(self, request) -> QueryResult: ...
    async def estimate_query(self, request) -> QueryEstimate | None: ...
    async def start_sync(self, config) -> JobRef: ...
    async def get_sync_status(self, job_ref) -> JobStatus: ...
    async def disconnect(self) -> DisconnectResult: ...
```

Operations that do not apply to a source should return a typed `CapabilityNotSupported` result, not a generic crash. A connector may expose provider-specific operations behind an extension interface, but the common orchestration path must only depend on the stable contract.

## Security rules

- Connector configuration contains a secret reference, not a plaintext secret.
- Credentials are loaded just-in-time by the server-side secret manager.
- Never log DSNs, tokens, passwords, private keys or authorization headers.
- Validate hostname/IP policy and block loopback, link-local and cloud metadata endpoints unless explicitly required by a private agent deployment.
- Require TLS verification by default. Any exception must be explicit, scoped and audited.
- Use read-only database identities for analytical query paths.
- Apply connector object scope and user authorization before query execution.
- Support explicit disconnect and credential revocation.

## Error contract

Normalize connector errors into stable categories:

- `AUTH_FAILED`
- `PERMISSION_DENIED`
- `CONNECTION_TIMEOUT`
- `SOURCE_UNAVAILABLE`
- `RATE_LIMITED`
- `SCHEMA_CHANGED`
- `OBJECT_NOT_FOUND`
- `QUERY_REJECTED`
- `QUERY_TIMEOUT`
- `CANCELLED`
- `SYNC_FAILED`
- `CAPABILITY_NOT_SUPPORTED`
- `UNKNOWN_CONNECTOR_ERROR`

Return a safe user message and a detailed internal diagnostic with correlation ID. Internal diagnostics must not contain secrets or sensitive row values.

## Connector conformance tests

Every connector must pass tests for authentication, disconnect, timeout, pagination, permission scope, object discovery, schema drift, rate limits, safe error handling, retry behavior, freshness labeling and no-secret logging. SQL-capable connectors must additionally test read-only restrictions, statement timeouts, parameter binding, object allowlists and cancellation.
