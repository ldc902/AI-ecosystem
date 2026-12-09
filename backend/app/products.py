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
MAX_PRODUCT_DESCRIPTION = 2_000


def new_workspace_product_requested(query: str) -> bool:
    """Identify requests for a new, independent workspace product.

    Evaluate clauses independently so a negated or explanatory mention of a
    new project cannot trigger product initialization for a separate tool call.
    """
    raw_task = " ".join(str(query or "").casefold().split())
    if not raw_task:
        return False

    product_type = (
        r"(?:products?|projects?|websites?|web\s+sites?|landing\s+pages?|"
        r"web\s+apps?|applications?|apps?|mobile\s+apps?|games?|dashboards?|"
        r"apis?|scripts?|software|programs?|tools?|prototypes?)"
    )
    explicit_pattern = (
        r"\b(?:brand-new|new|another|separate|independent|standalone)\s+"
        r"(?:(?:[a-z0-9-]+\s+){0,2})?"
        + product_type
        + r"\b(?!\s+(?:feature|functionality|component|module|screen|page|"
          r"route|endpoint|branch|version)\b)"
    )
    independent_pattern = (
        r"\b(?:brand-new|separate|independent|standalone)\s+"
        r"(?:(?:[a-z0-9-]+\s+){0,2})?"
        + product_type
        + r"\b"
    )
    existing_context = (
        r"\b(?:this|that|existing|current|previous|saved|selected|"
        r"the existing|the current|my existing|my current|our existing|our current)\s+"
        r"(?:software\s+)?(?:projects?|apps?|applications?|websites?|sites?|"
        r"products?|repositories?|repos?|codebases?|workspaces?)\b"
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

    # A conjunction such as "but" starts a new intent clause: "don't create an
    # app, but create a separate website" must still recognize the affirmative
    # second request without treating the first clause as permission.
    clauses = re.split(r"[.!?;]+|\b(?:but|however|instead)\b", raw_task)
    for raw_clause in clauses:
        task = re.sub(r"[^a-z0-9-]+", " ", raw_clause).strip()
        if not task or explanation_prefix.search(task):
            continue
        if re.search(negative_intent + r"[^.!?;]{0,120}" + creation_action, task):
            continue
        if re.search(
            negative_intent
            + r"[^.!?;]{0,120}\b(?:new|another|brand-new|separate|independent|standalone)\s+"
            + r"(?:(?:[a-z0-9-]+\s+){0,2})?"
            + product_type
            + r"\b",
            task,
        ) or re.search(
            r"\bno\s+(?:new|additional|separate|independent|standalone)\s+"
            + r"(?:(?:[a-z0-9-]+\s+){0,2})?"
            + product_type
            + r"\b",
            task,
        ):
            continue

        # An explicitly independent/standalone project takes precedence.
        # Otherwise, references to the current/saved project keep work in place.
        if re.search(independent_pattern, task):
            return True
        if re.search(existing_context, task):
            continue
        if re.search(explicit_pattern, task):
            return True

        # A direct standalone software build request is a new product when no
        # existing workspace scope or negation is present.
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
    git_artifact = r"(?:git\s+(?:repository|repo|project|product)|repository|repo)"
    direct_creation = (
        r"\b" + creation + r"\s+"
        r"(?:(?:a|an|the|new|fresh|git|local|brand[- ]new)\s+)*"
        + git_artifact
        + r"\b"
    )
    explicit_new = (
        r"\b(?:brand[- ]new|new|fresh|separate|independent|standalone)\s+"
        r"(?:git\s+)?(?:repository|repo|project|product)\b"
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
        r"prefer\s+not\s+to|no(?:\s+need(?:\s+(?:to|for))?|\s+reason(?:\s+(?:to|for))?)?)\b"
        r"[^.!?;]{0,120}\b(?:new|fresh|brand[- ]new|separate|independent|standalone)\s+"
        r"(?:git\s+)?(?:repository|repo|project|product)\b"
    )

    # Evaluate each clause separately. A later affirmative request may follow
    # an earlier prohibition, but a negated mention must never initialize a repo.
    clauses = re.split(r"[.!?;]+|\b(?:but|however|instead)\b", raw_task)
    for raw_clause in clauses:
        task = re.sub(r"[^a-z0-9-]+", " ", raw_clause).strip()
        if not task or explanation_prefix.search(task):
            continue
        if re.search(negative_creation, task) or re.search(negative_new_artifact, task):
            continue
        if re.search(direct_creation, task) or re.search(explicit_new, task):
            return True
    return False


def workspace_product_write_matches_task(query: str) -> bool:
    """Authorize local workspace-product writes in direct and tool-assisted requests."""
    task = " ".join(str(query or "").lower().split())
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
    if not re.search(artifact, task):
        return False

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
    positive_request = any(re.search(pattern, task) for pattern in actions)
    if not positive_request:
        return False

    first_action = re.search(action, task)
    if first_action:
        before = task[max(0, first_action.start() - 100):first_action.start()]
        if re.search(r"\b(?:don't|do not|never|avoid|without|must not|should not)\b", before):
            return False
    return True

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
