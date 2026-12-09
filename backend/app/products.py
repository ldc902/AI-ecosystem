import io
import re
import zipfile
from typing import Any


MAX_PRODUCT_FILES = 600
MAX_PRODUCT_FILE_BYTES = 300_000
MAX_PRODUCT_TOTAL_BYTES = 8_000_000
MAX_PRODUCT_NAME = 160
# Names containing "credential" or "secret" can be legitimate source modules and
# documentation; keep allowing those only for known text source/documentation types.
SAFE_CREDENTIAL_SOURCE_EXTENSIONS = {
    ".c", ".cc", ".cpp", ".cs", ".css", ".go", ".h", ".html",
    ".java", ".js", ".jsx", ".kt", ".md", ".mjs", ".cjs", ".php",
    ".ps1", ".py", ".rb", ".rs", ".sh", ".swift", ".ts", ".tsx",
}

# Detect obvious embedded credentials in source and documentation before accepting a
# product bundle. This is intentionally local and dependency-free; it complements
# filename checks, but is not a substitute for a full repository secret-scanning service.
_SENSITIVE_ASSIGNMENT_PATTERN = re.compile(
    r"""(?im)^[ \t]*(?:export[ \t]+)?"""
    r"""(?:(?:const|let|var|final|static|val|readonly)[ \t]+)?"""
    r"""["']?(?P<key>(?:[A-Za-z_][A-Za-z0-9.-]*[_-])?"""
    r"""(?:api[_-]?key|access[_-]?(?:token|key)|auth[_-]?token|"""
    r"""client[_-]?secret|private[_-]?key|password|passwd|"""
    r"""secret(?:[_-]?key)?|token|credentials?|authorization)"""
    r"""(?:[_-][A-Za-z0-9_.-]+)?)["']?[ \t]*"""
    r"""(?::[ \t]*(?:str|SecretStr|Optional\[str\]|string)[ \t]*)?"""
    r"""(?:=|:)[ \t]*"""
    r"""(?P<value>"[^"\r\n]*"|'[^'\r\n]*'|\$\{\{[^}\r\n]*\}\}|\$\{[^}\r\n]+\}|\{\{[^}\r\n]+\}\}|[^\s,#;]+)"""
)
_SENSITIVE_JSON_PROPERTY_PATTERN = re.compile(
    r"""(?i)["'](?P<key>(?:[A-Za-z_][A-Za-z0-9.-]*[_-])?"""
    r"""(?:api[_-]?key|access[_-]?(?:token|key)|auth[_-]?token|"""
    r"""client[_-]?secret|private[_-]?key|password|passwd|"""
    r"""secret(?:[_-]?key)?|token|credentials?|authorization)"""
    r"""(?:[_-][A-Za-z0-9_.-]+)?)["'][ \t]*:[ \t]*"""
    r"""(?P<value>"[^"\r\n]*"|'[^'\r\n]*')"""
)
_SECRET_VALUE_REFERENCE_PATTERN = re.compile(
    r"""(?i)^(?:os\.(?:getenv|environ)\b|process\.env\b|env\[|environ\[|"""
    r"""settings\.|config\.|vault\.|secret_manager\.|secrets_manager\.|"""
    r"""get_secret\(|load_secret\(|fetch_secret\(|secrets\.)"""
)
_SECRET_PLACEHOLDER_VALUES = {
    "", "none", "null", "nil", "undefined", "false", "true",
    "test", "test-token", "test_password", "example", "example-token",
    "sample", "sample-token", "dummy", "dummy-token", "fake",
    "placeholder", "placeholder-token", "redacted", "changeme",
    "change-me", "replace-me", "your-token", "your_api_key",
    "your_api_key_here", "api_key_here", "password", "secret",
    "token", "not-set", "set-me", "todo", "...", "***",
}
_KNOWN_SECRET_PATTERNS = (
    ("GitHub access token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack access token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Stripe secret key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("Twilio API key", re.compile(r"\bSK[0-9a-fA-F]{32}\b")),
    ("SendGrid API key", re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b")),
    ("JWT-like token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("database URL with embedded password", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^/\s:@]+:[^@\s/]+@[^/\s]+",
        re.IGNORECASE,
    )),
    ("Bearer access token", re.compile(
        r"\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}\b",
        re.IGNORECASE,
    )),
)


def _is_secret_placeholder_or_reference(raw_value: str) -> bool:
    """Allow blank values, clear placeholders, and references to external secrets."""
    raw = str(raw_value or "").strip()
    if not raw:
        return True

    quoted = len(raw) >= 2 and raw[0] in {"'", '"'} and raw[-1] == raw[0]
    value = raw[1:-1].strip() if quoted else raw.split("#", 1)[0].rstrip(",;").strip()
    if not value:
        return True

    if not quoted and _SECRET_VALUE_REFERENCE_PATTERN.match(value):
        return True
    if re.search(r"\$\{[^}]+\}|\{\{[^}]+\}\}|<[^>\r\n]{1,100}>", value):
        return True

    normalized = value.casefold().strip()
    if normalized in _SECRET_PLACEHOLDER_VALUES:
        return True
    if re.match(
        r"(?i)^(?:your[_ -]|replace[_ -]|change[_ -]|example[_ -]|sample[_ -]|"
        r"dummy[_ -]|fake[_ -]|placeholder[_ -]|redacted[_ -]|not[_ -]?set\b)",
        normalized,
    ):
        return True
    return False


def _is_github_actions_id_token_permission(path: str, key: str, raw_value: str) -> bool:
    """Recognize GitHub Actions' id-token permission level, not a credential value."""
    normalized_path = str(path or "").casefold()
    if not (
        normalized_path.startswith(".github/workflows/")
        and normalized_path.endswith((".yml", ".yaml"))
    ):
        return False
    normalized_key = re.sub(r"[_-]+", "-", str(key or "").casefold())
    normalized_value = str(raw_value or "").strip().strip(chr(34) + "'").casefold()
    return normalized_key == "id-token" and normalized_value in {"none", "read", "write"}


def _embedded_secret_kind(content: str, path: str = "") -> str | None:
    """Return a safe description of a detected credential without echoing its value."""
    if not isinstance(content, str) or not content:
        return None

    for description, pattern in _KNOWN_SECRET_PATTERNS:
        if pattern.search(content):
            return description

    for pattern in (_SENSITIVE_ASSIGNMENT_PATTERN, _SENSITIVE_JSON_PROPERTY_PATTERN):
        for match in pattern.finditer(content):
            if _is_github_actions_id_token_permission(path, match.group("key"), match.group("value")):
                continue
            if not _is_secret_placeholder_or_reference(match.group("value")):
                return "hard-coded sensitive assignment"
    return None

MAX_PRODUCT_DESCRIPTION = 2_000


def new_workspace_product_requested(query: str) -> bool:
    """Identify requests for a new, independent workspace product."""
    raw_task = " ".join(str(query or "").casefold().split())
    if not raw_task:
        return False

    product_type = (
        r"(?:products?|projects?|websites?|web\s+sites?|landing\s+pages?|"
        r"web\s+apps?|applications?|apps?|mobile\s+apps?|games?|dashboards?|"
        r"apis?|scripts?|software|programs?|tools?|prototypes?)"
    )
    explicit_prefix = (
        r"(?:(?!(?:features?|functionality|components?|modules?|screens?|pages?|"
        r"routes?|endpoints?|branches?|versions?|in|inside|within|on|for|to|of|"
        r"the|a|an|my|our|this|that)\b)[a-z0-9-]+\s+){0,2}"
    )
    explicit_pattern = (
        r"\b(?:brand-new|new|another|separate|independent|standalone)\s+"
        + explicit_prefix
        + product_type
        + r"\b"
    )
    independent_pattern = (
        r"\b(?:brand-new|separate|independent|standalone)\s+"
        + explicit_prefix
        + product_type
        + r"\b"
    )
    existing_context = (
        r"\b(?:this|that|the|my|our|existing|current|previous|saved|selected)\s+"
        r"(?:software\s+)?(?:projects?|apps?|applications?|websites?|sites?|"
        r"products?|repositories?|repos?|codebases?|workspaces?)\b"
    )
    local_feature_change = (
        r"\b(?:create|make|build|develop|implement|design|write|generate|produce|"
        r"add|update|edit|modify|revise|fix|refactor|extend|improve)\b"
        r"[^.!?;]{0,45}\b(?:features?|functionality|components?|modules?|screens?|"
        r"pages?|routes?|endpoints?|branches?|versions?)\b"
        r".{0,80}\b(?:in|inside|within|on|for|to)\s+"
        r"(?:(?:a|an|the|my|our|this|that|existing|current|previous|saved|selected)\s+)?"
        + product_type
        + r"\b"
    )
    local_product_change = (
        r"\b(?:new|another|additional)\s+"
        + product_type
        + r"\b.{0,80}\b(?:in|inside|within|on|for|to)\s+"
        r"(?:(?:a|an|the|my|our|this|that|existing|current|previous|saved|selected)\s+)?"
        + product_type
        + r"\b"
    )
    explanation_prefix = re.compile(
        r"^(?:please\s+)?(?:explain|describe|teach(?:\s+me)?|show\s+me\s+how|"
        r"how\s+(?:do\s+i|to|can\s+i)|what\s+(?:is|are)|what\s+if|"
        r"should\s+i|could\s+you\s+explain)\b"
    )
    negative_intent = (
        r"\b(?:do\s+not|don\s+t|never|avoid|without|must\s+not|should\s+not|"
        r"prefer\s+not\s+to|no\s+need(?:\s+to)?|no\s+reason\s+to)\b"
    )
    creation_action = (
        r"\b(?:create|make|build|develop|design|generate|produce|prototype|write|"
        r"creating|making|building|developing|designing|generating|producing)\b"
    )
    clause_pattern = (
        r"[.!?;,]+|\b(?:but|however|instead)\b|"
        r"\b(?:and|then)\s+(?=(?:please\s+)?(?:create|make|build|develop|design|"
        r"generate|produce|prototype|write|update|edit|modify|revise|fix|refactor|"
        r"extend|improve|add)\b)"
    )

    for raw_clause in re.split(clause_pattern, raw_task):
        task = re.sub(r"[^a-z0-9-]+", " ", raw_clause.casefold()).strip()
        task = re.sub(r"^(?:and|then)\s+", "", task)
        if not task or explanation_prefix.search(task):
            continue
        if re.search(negative_intent + r"[^.!?;]{0,120}" + creation_action, task):
            continue
        if re.search(
            negative_intent
            + r"[^.!?;]{0,120}\b(?:new|another|brand-new|separate|independent|standalone)\s+"
            + explicit_prefix
            + product_type
            + r"\b",
            task,
        ) or re.search(
            r"\bno\s+(?:new|additional|separate|independent|standalone)\s+"
            + explicit_prefix
            + product_type
            + r"\b",
            task,
        ):
            continue
        # A feature/page/branch inside an app or repository is a change to that
        # existing workspace, not a request to create another product around it.
        if re.search(local_feature_change, task) or re.search(local_product_change, task):
            continue
        if re.search(independent_pattern, task):
            return True
        if re.search(existing_context, task):
            continue
        if re.search(explicit_pattern, task):
            return True

        # Preserve concise standalone build requests ("Build a dashboard") while
        # avoiding matches against an application mentioned only as a container.
        if re.search(creation_action, task) and re.search(product_type, task):
            return True
    return False


def new_git_workspace_requested(query: str) -> bool:
    """Detect explicit requests to initialize a new Git-backed workspace."""
    raw_task = " ".join(str(query or "").casefold().split())
    if not raw_task:
        return False

    explanation_prefix = re.compile(
        r"^(?:please\s+)?(?:explain|describe|teach(?:\s+me)?|show\s+me\s+how|"
        r"how\s+(?:do\s+i|to)|what\s+(?:is|are))\b"
    )
    creation = (
        r"(?:create|initialize|initialise|init|start|set\s+up|setup|make|build)"
    )
    git_artifact = r"(?:git\s+(?:repository|repo|project|product)|repository|repo)\b"
    artifact_not_branch = r"\b(?!\s+(?:branch(?:es)?|commits?|tags?)\b)"
    direct_creation = (
        r"\b" + creation + r"\s+"
        r"(?:(?:a|an|the|new|fresh|git|local|brand[- ]new)\s+)*"
        + git_artifact
        + artifact_not_branch
    )
    explicit_new = (
        r"\b(?:brand[- ]new|new|fresh|separate|independent|standalone)\s+"
        r"(?:git\s+)?(?:repository|repo|project|product)\b"
        + artifact_not_branch
    )
    negative_creation = (
        r"\b(?:do\s+not|don\s+t|never|avoid|without|must\s+not|should\s+not|"
        r"prefer\s+not\s+to|no\s+need(?:\s+to)?|no\s+reason\s+to)\b"
        r"[^.!?;]{0,120}\b"
        + creation
        + r"\b"
    )
    negative_new_artifact = (
        r"\b(?:do\s+not|don\s+t|never|avoid|without|must\s+not|should\s+not|"
        r"prefer\s+not\s+to|no(?:\s+need(?:\s+(?:to|for))?|"
        r"\s+reason(?:\s+(?:to|for))?)?)\b"
        r"[^.!?;]{0,120}\b(?:new|fresh|brand[- ]new|separate|independent|standalone)\s+"
        r"(?:git\s+)?(?:repository|repo|project|product)"
        + artifact_not_branch
    )
    clause_pattern = (
        r"[.!?;,]+|\b(?:but|however|instead)\b|"
        r"\b(?:and|then)\s+(?=(?:please\s+)?(?:create|initialize|initialise|init|"
        r"start|set\s+up|setup|make|build)\b)"
    )

    for raw_clause in re.split(clause_pattern, raw_task):
        task = re.sub(r"[^a-z0-9-]+", " ", raw_clause.casefold()).strip()
        task = re.sub(r"^(?:and|then)\s+", "", task)
        if not task or explanation_prefix.search(task):
            continue
        if re.search(negative_creation, task) or re.search(negative_new_artifact, task):
            continue
        if re.search(direct_creation, task) or re.search(explicit_new, task):
            return True
    return False


def workspace_product_write_matches_task(query: str) -> bool:
    """Authorize local workspace-product writes in direct and tool-assisted requests."""
    task = " ".join(str(query or "").casefold().split())
    if not task:
        return False

    if re.match(
        r"^(?:please\s+)?(?:explain|describe|teach|show me how|what is|how do i|how can i|how to)\b",
        task,
    ):
        return False

    action = (
        r"(?:create|make|build|develop|implement|design|write|generate|produce|"
        r"prototype|update|edit|modify|revise|fix|refactor|extend|improve|add)"
    )
    artifact = (
        r"\b(?:products?|projects?|websites?|web\s+sites?|web\s+apps?|"
        r"applications?|apps?|mobile\s+apps?|games?|dashboards?|apis?|scripts?|"
        r"software|programs?|tools?|prototypes?|codebases?|code|repositories?|repos?|"
        r"source\s+files?|files?|modules?|features?|components?|pages?|sites?|services?)\b"
    )
    actions = (
        rf"^(?:please\s+)?{action}\b",
        rf"^(?:can|could|would|will)\s+you\s+(?:please\s+)?{action}\b",
        rf"^(?:i want|i need)\s+(?:you to|to)\s+{action}\b",
        rf"^(?:i would like|i'd like)\s+(?:you to|to)\s+{action}\b",
        rf"^(?:help me|go ahead and)\s+{action}\b",
        rf"^(?:(?:please\s+)?use|using)\s+(?:the\s+)?(?:powershell|pwsh|git|workspace tools?)\b.{{0,120}}\bto\s+{action}\b",
        rf"^(?:can|could|would|will)\s+you\s+(?:please\s+)?use\s+(?:the\s+)?(?:powershell|pwsh|git|workspace tools?)\b.{{0,120}}\bto\s+{action}\b",
        rf"\b(?:and then|then|also|next|after that)\s+(?:please\s+)?{action}\b",
        rf"\bplease\s+{action}\b",
        rf"[.!?;]\s*(?:please\s+)?{action}\b",
    )
    negative_before_action = (
        r"\b(?:don't|do not|never|avoid|without|must not|should not|"
        r"prefer not to|no need(?: to)?|no reason to)\b"
    )
    clause_pattern = (
        r"[.!?;,]+|\b(?:but|however|instead)\b|"
        r"\b(?:and|then)\s+(?=(?:please\s+)?(?:create|make|build|develop|implement|"
        r"design|write|generate|produce|prototype|update|edit|modify|revise|fix|"
        r"refactor|extend|improve|add)\b)"
    )

    for raw_clause in re.split(clause_pattern, task):
        clause = re.sub(r"^(?:and|then|also)\s+", "", raw_clause.strip())
        if not clause or not re.search(artifact, clause):
            continue
        if not any(re.search(pattern, clause) for pattern in actions):
            continue
        first_action = re.search(action, clause)
        if first_action:
            before = clause[max(0, first_action.start() - 120):first_action.start()]
            if re.search(negative_before_action, before):
                continue
        return True
    return False


def validate_product_files(files: Any) -> dict[str, str]:
    """Validate a bounded source tree before it is stored or packaged."""
    if not isinstance(files, dict):
        raise ValueError("Product files must be a JSON object mapping relative paths to text content.")
    if not files:
        raise ValueError("A product must contain at least one file.")
    if len(files) > MAX_PRODUCT_FILES:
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
        credential_or_secret_name = bool(
            re.search(r"(?:^|[._-])(private[_-]?key|credentials?|secrets?)(?:[._-]|$)", basename)
        )
        file_extension = "." + basename.rsplit(".", 1)[-1] if "." in basename else ""
        if basename.startswith(".env") or (
            credential_or_secret_name and file_extension not in SAFE_CREDENTIAL_SOURCE_EXTENSIONS
        ):
            raise ValueError("Private credentials and secret files are not allowed in product bundles.")
        if lowered.endswith((".pem", ".key", ".p12", ".pfx", ".keystore")):
            raise ValueError("Private key and certificate files are not allowed in product bundles.")

        embedded_secret = _embedded_secret_kind(raw_content, path)
        if embedded_secret:
            raise ValueError(
                f"File '{path}' contains an embedded credential ({embedded_secret}). "
                "Load credentials from environment variables or a secret manager instead."
            )

        encoded = raw_content.encode("utf-8")
        if len(encoded) > MAX_PRODUCT_FILE_BYTES:
            raise ValueError(f"File '{path}' exceeds the {MAX_PRODUCT_FILE_BYTES}-byte limit.")
        total_bytes += len(encoded)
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


def build_product_archive(name: str, files: dict[str, str]) -> bytes:
    """Build an in-memory ZIP after applying the same path and size policy as storage."""
    safe_files = validate_product_files(files)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in sorted(safe_files.items()):
            archive.writestr(path, content)
    return buffer.getvalue()



def product_check_matches_task(query: str) -> bool:
    """Require an explicit software task before spending sandbox resources."""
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
        "program", "prototype", "tool",
    }
    words = set(re.findall(r"[a-z0-9]+", task))
    return bool(words.intersection(action_terms) and words.intersection(product_terms))
