# Native plugin registration

The Tools page reads OpenAPI and MCP connections directly from the shared
integration inventory. Those services appear automatically when a connection
is created or discovered; no frontend change is required.

For a provider-backed native plugin (a service implemented by the backend
rather than described by a remote OpenAPI/MCP document), add one Python module
inside `backend/app/native_plugins/`. The package is auto-discovered by
`app.native_services`; do not add the module to a central import list.

Each plugin module registers one `NativeServiceDefinition`:

```python
from app.native_services import NativeServiceDefinition, register_native_service
from app.example_service import supports_example_service

register_native_service(NativeServiceDefinition(
    integration_id="example-service",
    name="Example service",
    base_url="https://api.example.com",
    provider_types=("example_service",),
    supports=supports_example_service,
    operations=(
        {
            "operation_id": "list_examples",
            "method": "GET",
            "path": "/examples",
            "summary": "List example records",
            "permission": "read",
        },
        {
            "operation_id": "create_example",
            "method": "POST",
            "path": "/examples",
            "summary": "Create an example record",
            "permission": "write",
        },
    ),
    tool_operations={
        "list_examples_tool": "list_examples",
        "create_example_tool": "create_example",
    },
))
```

Registration fields:

- `integration_id`: stable, unique service ID used for saved agent grants.
- `name` and `base_url`: service card identity and endpoint shown in Tools.
- `provider_types`: prefixes for the matching credential entries in Providers.
- `supports`: validates that the configured credential and endpoint are suitable.
- `operations`: one authoritative catalogue used by the Tools UI and permission
  API. Each operation has an ID, HTTP method, path, summary and permission class
  (`read`, `write`, `update` or `delete`).
- `tool_operations`: maps each backend executor tool name to its operation ID.
  The shared runtime permission guard uses this mapping automatically.

The backend still needs an executor implementation for each tool name. The
registration handles visibility, per-agent permission metadata and permission
enforcement; it does not invent an API integration or an action handler.

A registered provider-backed service appears in Tools even before its API key
is configured. It is shown as disconnected until the matching provider has a
valid, enabled credential.

Do not create synthetic provider entries for model-only providers (for example,
a chat-completion provider). They belong in Providers unless they expose a
distinct agent tool with its own operation catalogue.

Native OAuth services may continue to create their own
`IntegrationConnection` rows through their account-linking flow. Their
connection rows are shown automatically; their native operation catalogue and
executor must be registered with the corresponding OAuth integration logic.
