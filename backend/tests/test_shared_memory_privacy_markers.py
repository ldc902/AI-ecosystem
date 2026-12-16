import pytest

from app.agent_core import _shared_workflow_context


@pytest.mark.parametrize(
    "marker",
    [
        "Prior tool conversation:\n",
        "Prior tool conversation:\r\n",
        "prior tool conversation:\n",
        "### **Prior tool conversation:**\\n",
        "- Prior tool conversation:\\n",
        "Prior tool conversation:\\r",
        "  PRIOR TOOL CONVERSATION:  \r\n",
    ],
)
def test_shared_memory_removes_private_tool_history_marker_variants(marker):
    shared_context = "Upstream: approved project context.\n" + marker + (
        "tool: PRIVATE_TOOL_RESULT_SENTINEL"
    )

    sanitized = _shared_workflow_context(shared_context)

    assert sanitized == "Upstream: approved project context."
    assert "PRIVATE_TOOL_RESULT_SENTINEL" not in sanitized


def test_shared_memory_does_not_truncate_an_inline_marker_mention():
    context = (
        "The phrase 'Prior tool conversation:' is a section label, "
        "not a private transcript boundary."
    )

    assert _shared_workflow_context(context) == context
