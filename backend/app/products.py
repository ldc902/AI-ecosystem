import base64
import binascii
import hashlib
import io
import json
import re
import zipfile
from typing import Any


MAX_PRODUCT_FILES = 100
MAX_PRODUCT_FILE_BYTES = 300_000
MAX_PRODUCT_TOTAL_BYTES = 3_000_000
MAX_PRODUCT_NAME = 160
MAX_PRODUCT_DESCRIPTION = 2_000

# Binary uploads are encoded inside the existing JSON product tree. This
# preserves the current database schema while allowing ZIP export to restore
# the exact original bytes.
BINARY_PRODUCT_FILE_PREFIX = "__AI_ECOSYSTEM_BINARY_BASE64__:"


def is_binary_product_file(content: str) -> bool:
    return isinstance(content, str) and content.startswith(BINARY_PRODUCT_FILE_PREFIX)


def decode_binary_product_file(content: str, *, path: str = "file") -> bytes:
    if not is_binary_product_file(content):
        raise ValueError(f"File '{path}' is not stored as a binary upload.")
    encoded = content[len(BINARY_PRODUCT_FILE_PREFIX):]
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Binary file '{path}' contains invalid Base64 data.") from exc
    # Reject non-canonical encodings and corrupted JSON values deterministically.
    if base64.b64encode(decoded).decode("ascii") != encoded:
        raise ValueError(f"Binary file '{path}' contains invalid Base64 data.")
    return decoded


def product_file_size(content: str, *, path: str = "file") -> int:
    if is_binary_product_file(content):
        return len(decode_binary_product_file(content, path=path))
    return len(content.encode("utf-8"))


def product_revision_sha256(files: dict[str, str]) -> str:
    """Fingerprint a validated product tree using the handoff revision contract.

    Binary entries retain their internal prefix-plus-Base64 representation so
    this digest remains identical before and after a read-only product handoff.
    """
    canonical = json.dumps(
        {str(path): str(content) for path, content in files.items()},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


PRODUCT_CHECK_ACTIONS = frozenset({
    "python_compile",
    "python_tests",
    "python_run",
    "node_check",
    "node_run",
    "npm_build",
    "html_check",
    "node_dependency_check",
    "openapi_check",
    "document_check",
    "api_smoke_test",
})
PRODUCT_CHECK_FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"


def classify_product_check_evidence(
    *,
    product_id: str,
    current_revision_sha256: str,
    audit_status: str,
    arguments: Any,
    result: Any,
) -> dict[str, Any]:
    """Classify one saved sandbox-check receipt against the exact current product revision.

    The action audit, tool identity, revision algorithm, artifact fingerprint,
    file count, sandbox result and zero exit code must agree before a check
    counts as verified for the current saved revision.
    """
    recorded = arguments if isinstance(arguments, dict) else {}
    payload = result if isinstance(result, dict) else {}
    fingerprint = recorded.get("artifact_revision_sha256")
    recorded_algorithm = recorded.get("artifact_fingerprint_algorithm")
    result_fingerprint = payload.get("artifact_revision_sha256")
    result_algorithm = payload.get("artifact_fingerprint_algorithm")

    if not isinstance(fingerprint, str) or not fingerprint or not recorded_algorithm:
        state = "legacy_unknown"
        matches_current_revision = None
    elif not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        state = "invalid_evidence"
        matches_current_revision = None
    elif recorded_algorithm != PRODUCT_CHECK_FINGERPRINT_ALGORITHM:
        state = "invalid_evidence"
        matches_current_revision = None
    elif not isinstance(current_revision_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", current_revision_sha256
    ):
        state = "invalid_evidence"
        matches_current_revision = None
    elif fingerprint != current_revision_sha256:
        state = "stale"
        matches_current_revision = False
    else:
        matches_current_revision = True
        action = recorded.get("action")
        file_count = recorded.get("artifact_file_count")
        result_file_count = payload.get("artifact_file_count")
        file_count_valid = (
            type(file_count) is int
            and file_count >= 1
            and type(result_file_count) is int
            and result_file_count == file_count
        )
        evidence_identity_valid = (
            recorded.get("product_id") == product_id
            and payload.get("product_id") == product_id
            and isinstance(action, str)
            and action in PRODUCT_CHECK_ACTIONS
            and payload.get("action") == action
            and result_fingerprint == fingerprint
            and result_algorithm == recorded_algorithm
            and file_count_valid
        )
        if not evidence_identity_valid:
            state = "invalid_evidence"
        elif (
            str(audit_status or "").strip().lower() == "failed"
            or str(payload.get("status") or "").strip().lower() == "failed"
            or (type(payload.get("exit_code")) is int and payload.get("exit_code") != 0)
        ):
            state = "current_failed"
        elif (
            str(audit_status or "").strip().lower() == "executed"
            and str(payload.get("status") or "").strip().lower() == "passed"
            and type(payload.get("exit_code")) is int
            and payload.get("exit_code") == 0
        ):
            state = "current_passed"
        else:
            state = "current_unverified"

    return {
        "verification_state": state,
        "matches_current_revision": matches_current_revision,
        "verified_for_current_revision": state == "current_passed",
    }


def validate_product_files(
    files: Any,
    *,
    enforce_file_count_limit: bool = True,
    allow_empty: bool = False,
) -> dict[str, str]:
    """Validate a product tree.

    New writes enforce the file-count cap. Existing persisted trees can be read
    with that one legacy limit disabled while all path, credential, per-file,
    and total-size checks remain active.
    """
    if not isinstance(files, dict):
        raise ValueError("Product files must be a JSON object mapping relative paths to text or encoded binary content.")
    if not files and not allow_empty:
        raise ValueError("A product must contain at least one file.")
    if enforce_file_count_limit and len(files) > MAX_PRODUCT_FILES:
        raise ValueError(f"A product can contain at most {MAX_PRODUCT_FILES} files.")

    result: dict[str, str] = {}
    total_bytes = 0
    for raw_path, raw_content in files.items():
        if not isinstance(raw_path, str) or not isinstance(raw_content, str):
            raise ValueError("Every product file must have a string path and string content.")
        path = raw_path.strip()
        if (
            not path
            or len(path) > 240
            or "\x00" in path
            or "\\" in path
            or ":" in path
            or any(ord(char) < 32 for char in path)
        ):
            raise ValueError("Product file paths must be safe relative POSIX paths.")
        if path.startswith("/") or path.startswith("~"):
            raise ValueError("Absolute paths are not allowed in a product.")
        parts = path.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError("Product paths cannot contain empty, '.' or '..' segments.")
        lowered_parts = [part.lower() for part in parts]
        if any(part == ".env" or part.startswith(".env.") for part in lowered_parts):
            raise ValueError("Environment files and secrets must not be stored in a product bundle.")
        if any(part in {".git", "node_modules", "__pycache__", ".venv", "venv"} for part in lowered_parts):
            raise ValueError("Dependency caches, virtual environments and Git internals cannot be stored in product bundles.")
        lowered = path.lower()
        basename = parts[-1].lower()
        if basename in {
            "id_rsa", "id_ed25519", "credentials.json", "secrets.json",
            ".npmrc", ".pypirc", ".netrc", ".htpasswd", "auth.json",
        }:
            raise ValueError("Private credentials and secret files are not allowed in product bundles.")
        if basename.startswith(".env") or re.search(r"(?:^|[._-])(private[_-]?key|credentials?|secrets?)(?:[._-]|$)", basename):
            raise ValueError("Private credentials and secret files are not allowed in product bundles.")
        if lowered.endswith((".pem", ".key", ".p12", ".pfx", ".keystore")):
            raise ValueError("Private key and certificate files are not allowed in product bundles.")

        file_size = product_file_size(raw_content, path=path)
        if file_size > MAX_PRODUCT_FILE_BYTES:
            raise ValueError(f"File '{path}' exceeds the {MAX_PRODUCT_FILE_BYTES}-byte limit.")
        total_bytes += file_size
        if total_bytes > MAX_PRODUCT_TOTAL_BYTES:
            raise ValueError(f"A product source bundle cannot exceed {MAX_PRODUCT_TOTAL_BYTES} bytes.")
        if path in result:
            raise ValueError(f"Duplicate product file path: {path}.")
        result[path] = raw_content

    return result


def validate_product_name(value: str) -> str:
    cleaned = " ".join(str(value or "").split())
    if not cleaned or len(cleaned) > MAX_PRODUCT_NAME:
        raise ValueError(f"Product names must contain 1 to {MAX_PRODUCT_NAME} characters.")
    if any(ord(char) < 32 for char in cleaned):
        raise ValueError("Product names cannot contain control characters.")
    return cleaned


def validate_product_description(value: str | None) -> str:
    cleaned = str(value or "").strip()
    if len(cleaned) > MAX_PRODUCT_DESCRIPTION:
        raise ValueError(f"Product descriptions cannot exceed {MAX_PRODUCT_DESCRIPTION} characters.")
    return cleaned


def build_product_archive(
    name: str,
    files: dict[str, str],
    *,
    enforce_file_count_limit: bool = True,
    allow_empty: bool = False,
) -> bytes:
    """Build an in-memory ZIP after applying product path and size validation."""
    safe_files = validate_product_files(
        files,
        enforce_file_count_limit=enforce_file_count_limit,
        allow_empty=allow_empty,
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in sorted(safe_files.items()):
            archive.writestr(
                path,
                decode_binary_product_file(content, path=path)
                if is_binary_product_file(content)
                else content,
            )
    return buffer.getvalue()



def product_check_matches_task(query: str) -> bool:
    """Require an explicit product/artifact verification task before sandbox use."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False
    if re.search(
        r"\b(don't|do not|never|without|avoid)\b.{0,80}\b(build|test|check|run|compile|execute|debug)\b",
        task,
    ):
        return False
    action_terms = {
        "create", "make", "build", "develop", "implement", "design",
        "write", "generate", "produce", "test", "check", "validate", "verify",
        "run", "compile", "debug", "execute", "prototype",
    }
    product_terms = {
        "product", "project", "code", "app", "application", "website",
        "webpage", "site", "game", "dashboard", "api", "script", "software",
        "program", "prototype", "tool", "document", "file", "dataset",
        "data", "spreadsheet", "report", "markdown", "csv", "json", "yaml",
        "xml", "toml", "configuration", "config",
    }
    words = set(re.findall(r"[a-z0-9]+", task))
    return bool(words.intersection(action_terms) and words.intersection(product_terms))
