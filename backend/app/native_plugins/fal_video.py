"""fal.ai video generation native plugin registration."""

from app.fal_video import FAL_QUEUE_BASE_URL, supports_fal_video_generation
from app.native_services import NativeServiceDefinition, register_native_service


register_native_service(NativeServiceDefinition(
    integration_id="fal-video-generator",
    name="fal.ai Kling 4.0 video",
    base_url=FAL_QUEUE_BASE_URL,
    provider_types=("fal", "fal_ai", "falai"),
    supports=supports_fal_video_generation,
    operations=(
        {
            "operation_id": "generate_workspace_video",
            "method": "POST",
            "path": "/kling/v4/text-to-video",
            "summary": "Generate an MP4 video using fal.ai Kling",
            "permission": "generate",
        },
    ),
    tool_operations={"generate_workspace_video": "generate_workspace_video"},
))
