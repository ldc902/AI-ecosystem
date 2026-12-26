"""OpenAI GPT Image native plugin registration."""

from app.native_services import NativeServiceDefinition, register_native_service
from app.openai_media import supports_openai_image_generation


register_native_service(NativeServiceDefinition(
    integration_id="openai-image-generator",
    name="OpenAI GPT Image",
    base_url="https://api.openai.com/v1",
    provider_types=("openai",),
    supports=supports_openai_image_generation,
    operations=(
        {
            "operation_id": "generate_workspace_image",
            "method": "POST",
            "path": "/v1/images/generations",
            "summary": "Generate an image using OpenAI GPT Image",
            "permission": "generate",
        },
        {
            "operation_id": "edit_workspace_image",
            "method": "POST",
            "path": "/v1/images/edits",
            "summary": "Edit an existing image using OpenAI GPT Image",
            "permission": "generate",
        },
        {
            "operation_id": "generate_workspace_animation",
            "method": "POST",
            "path": "/v1/images/generations",
            "summary": "Generate an animated image using OpenAI GPT Image",
            "permission": "generate",
        },
    ),
    tool_operations={
        "generate_workspace_image": "generate_workspace_image",
        "edit_workspace_image": "edit_workspace_image",
        "generate_workspace_animation": "generate_workspace_animation",
    },
))
