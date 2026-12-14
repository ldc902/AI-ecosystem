"""Resend email sender native plugin registration."""

from app.native_services import NativeServiceDefinition, register_native_service
from app.resend_email import RESEND_API_BASE_URL, supports_resend_email


register_native_service(NativeServiceDefinition(
    integration_id="resend-email-sender",
    name="Resend email",
    base_url=RESEND_API_BASE_URL,
    provider_types=("resend",),
    supports=supports_resend_email,
    operations=(
        {
            "operation_id": "send_workspace_email",
            "method": "POST",
            "path": "/emails",
            "summary": "Send an email using the workspace Resend account",
            "permission": "write",
        },
    ),
    tool_operations={"send_workspace_email": "send_workspace_email"},
))
