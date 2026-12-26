from app.universal_agent import (
    CAPABILITY_DOMAINS,
    UNIVERSAL_EXECUTION_PRINCIPLES,
    build_universal_agent_contract,
    classify_capability_domains,
    is_external_connection_task,
    is_product_or_service_build_task,
    is_media_production_task,
    task_requires_model_planning,
    task_requires_tool_execution,
)


def test_every_agent_gets_the_same_general_purpose_capability_contract():
    contract = build_universal_agent_contract(
        "Build a SaaS product, research competitors, launch marketing and track revenue.",
        allow_auto_spawn=False,
    )
    assert "applies to every agent" in contract
    assert "never limit the kinds of work" in contract
    assert "closed execution loop" in contract
    assert "interpret the actual result" in contract
    assert "Never mistake a plan, a connection, or one tool call for task completion." in contract
    assert "one bounded repair attempt" in contract
    assert "Never use text repair to simulate a missing tool result" in contract
    assert "A failed tool call is feedback, not automatic completion" in contract
    assert "Never bypass permission or approval boundaries" in contract
    assert "research" in contract
    assert "engineering" in contract
    assert "marketing" in contract
    assert "finance" in contract
    assert "automatic child-agent creation is disabled" in contract
    assert "analyze the request and context" in contract
    assert "evaluate feasibility" in contract
    assert "ordered strategy" in contract
    assert "does not add tools, credentials, budget, permissions" in contract


def test_versatility_means_any_task_scope_not_simultaneous_execution():
    contract = build_universal_agent_contract(
        "Transcribe a handwritten archive and create a searchable family-history index.",
        allow_auto_spawn=False,
    )

    assert "breadth of task scope" in contract
    assert "any kind of user task" in contract
    assert "does not mean that one agent must execute several tasks simultaneously" in contract
    assert "non-exhaustive routing metadata" in contract
    assert "not a task allowlist, role boundary, or capability ceiling" in contract
    assert "An unclassified task is still a valid task" in contract
    assert "Concurrency is a separate workflow scheduling concern" in contract
    assert "No catalogue label matched" in contract


def test_searchable_adjective_does_not_create_a_research_route():
    assert classify_capability_domains(
        "Transcribe a handwritten archive and create a searchable family-history index."
    ) == []
    assert "research" in classify_capability_domains("Search the archive for related letters.")


def test_capability_classification_is_stable_and_not_a_role_allowlist():
    domains = classify_capability_domains(
        "Research customer demand, build an API, sell the service and measure profit."
    )
    assert domains == ["research", "engineering", "business", "sales", "finance"]
    assert [name for name, _ in CAPABILITY_DOMAINS] != domains


def test_building_tools_agents_and_source_code_is_product_delivery_work():
    for task in (
        "Build a tool that generates videos.",
        "Develop an autonomous agent for software creation.",
        "Create a plugin that connects two applications.",
        "Implement a source-code utility for researching documentation.",
    ):
        assert is_product_or_service_build_task(task), task
        contract = build_universal_agent_contract(task, allow_auto_spawn=False)
        assert "Create a complete working vertical slice" in contract
        assert "tests" in contract


def test_media_production_contract_distinguishes_clips_from_full_films():
    contract = build_universal_agent_contract(
        "Create a short film with a script, storyboard, dialogue and several scenes.",
        allow_auto_spawn=False,
    )
    assert "still image, animated image/GIF, short MP4 clip, edited video, or long-form film" in contract
    assert "A single generated clip is not a completed long-form film." in contract
    assert "editing/assembly capability" in contract
    assert "Verify that each requested asset was saved" in contract
    assert "set preserve_source_audio=true" in contract
    assert "mixes underneath the original scene audio at a lower level" in contract


def test_media_production_contract_is_not_added_to_explanatory_text_requests():
    contract = build_universal_agent_contract(
        "Explain how short films are usually edited.",
        allow_auto_spawn=False,
    )
    assert is_media_production_task("Create a documentary with multiple scenes.") is True
    assert is_media_production_task("Explain how documentaries are edited.") is False
    assert "Media creation, filmmaking and video-production contract" not in contract


def test_product_deliverable_does_not_implicitly_mean_business_monetization():
    domains = classify_capability_domains("Deliver a product launch package.")
    assert "product" in domains
    assert "business" not in domains

    monetization_domains = classify_capability_domains(
        "Evaluate product monetization and forecast revenue."
    )
    assert "product" in monetization_domains
    assert "business" in monetization_domains
    assert "finance" in monetization_domains


def test_email_content_is_not_automatically_media_creation():
    email_domains = classify_capability_domains(
        "Prepare the launch email content for the authorized recipients."
    )
    assert "communications" in email_domains
    assert "creation" not in email_domains

    authored_content_domains = classify_capability_domains(
        "Write content and create a video for the launch campaign."
    )
    assert "creation" in authored_content_domains
    assert "marketing" in authored_content_domains


def test_business_goal_contract_keeps_generic_monetization_principles_in_universal_layer():
    contract = build_universal_agent_contract(
        "Find a profitable business opportunity and generate revenue.",
        allow_auto_spawn=True,
    )
    for phrase in (
        "all lawful ways to earn",
        "not only starting a business",
        "risk-adjusted net income",
        "actual cash received",
        "delegation",
    ):
        assert phrase in contract
    assert "decide whether delegation materially improves this task" in contract
    # Income-discovery details are an optional orchestrator extension, not part of the universal core.
    assert "Autonomous income discovery and evaluation" not in contract


def test_simple_text_tasks_bypass_tool_selection_and_use_kernel_planning():
    text_tasks = (
        "Hello.",
        "Write a short thank-you note.",
        "Explain how to build a website.",
        "Calculate 17 multiplied by 23.",
        "Explain how net present value is calculated.",

        "Translate this sentence into French: Good morning.",
        "Draft a concise email asking to reschedule a meeting.",
        "Explain how to save a PDF document.",
        "Write a short video script about teamwork.",
        "Write a short film script.",
        "Explain how to create a short movie.",
        "List three reasons why automated testing matters.",
        "Explain how to delegate subtasks to specialist agents.",
    )
    for task in text_tasks:
        assert task_requires_tool_execution(task) is False, task
        assert task_requires_model_planning(task) is False, task


def test_real_execution_research_and_artifact_requests_keep_tool_capabilities():
    tool_tasks = (
        "Research the latest pricing for this API.",
        "Model this project case: initial investment 100 USD, future net cash flows 60 USD and 60 USD, discount rate 10% per period.",
        "Analyze business unit economics for a $50 price, $20 variable cost, and $900 monthly fixed costs.",
        "Merge this pull request after checking its status.",
        "Rebase the feature branch onto main.",
        "Could you commit the changes to the named repository?",
        "Review the PR and merge it only after CI passes.",
        "Could you search the web for three independent reviews?",
        "Click the Documentation link on the website and read the page.",
        "Use the browser to fill the public search field and inspect results.",
        "Maintain private working files for this agent.",
        "Coordinate the work and delegate specialist subtasks.",
        "Delegate the research to a specialist agent.",
        "Assign the market brief to a specialist agent.",
        "Create a short film with animated sequences.",
        "Assemble a feature film from these video scenes.",
        "Produce a movie trailer from this concept.",
        "Write a tool that generates videos.",
        "Write code for a small calculation utility.",
        "Build a tool that generates and edits videos.",
        "Develop a plugin that connects this app to a service.",
        "Create a playable game and save its source code.",
        "Create a utility for researching technical documentation.",
        "Could you help me create an image for this product?",
        "Write a film script and then generate the video.",
        "Add subtitles to this video.",
        "Burn captions into this movie.",
        "Subtitle this single video clip and keep its sound.",
        "Write a short report as a PDF file.",
        "Draw a simple flowchart for this process.",
        "Draft the update and then send it to the team.",
        "Create a customer record now with name 'Approval pause test'.",
        "The customer record must be ready for the next workflow stage.",

        "Update the customer record with the supplied details.",
        "Delete the duplicate contact from the CRM.",
        "Prepare a practical product launch plan and identify useful deliverables.",
        "Build a small web app with a working login form.",
        "Create an image of a lighthouse at sunset.",
        "Run the test suite in this repository and fix failing tests.",
        "Find three current suppliers and compare their prices.",
        "Send the approved status email to the recipients.",
        "Connect this application to the payment provider API.",
        "What is the latest version of the Python release?",
    )
    for task in tool_tasks:
        assert task_requires_tool_execution(task) is True, task
        assert task_requires_model_planning(task) is True, task


def test_evidence_reviews_route_to_tools_but_review_explanations_do_not():
    evidence_review_tasks = (
        "Review the first specialist's findings and add an independent critique.",
        "Audit the implementation report and list unresolved risks.",
        "Critique the research evidence and validate the conclusions.",
        "Review the proposed software changes before release.",
    )
    for task in evidence_review_tasks:
        assert task_requires_tool_execution(task) is True, task
        assert task_requires_model_planning(task) is True, task

    explanatory_requests = (
        "Explain how to review specialist findings.",
        "Describe common ways to critique a research report.",
        "Explain what an implementation audit should cover.",
    )
    for task in explanatory_requests:
        assert task_requires_tool_execution(task) is False, task


def test_market_assessments_route_to_research_tools_but_explanations_do_not():
    market_assessment_tasks = (
        "Assess the battery recycling market.",
        "Analyze the competitive landscape of battery recycling.",
        "Evaluate market conditions across battery recycling companies.",
        "Prepare a market assessment for the industrial robotics sector.",
        "Estimate target customer segments and market demand.",
        "Quantify the addressable market for battery storage.",
        "Size the industrial robotics market.",
        "Forecast demand across the electric vehicle charging market.",
    )
    for task in market_assessment_tasks:
        assert task_requires_tool_execution(task) is True, task
        assert task_requires_model_planning(task) is True, task

    explanatory_requests = (
        "Explain how to assess the battery recycling market.",
        "Explain how to estimate target customer segments and market demand.",
        "Describe common methods for industry analysis.",
        "Explain what a competitive landscape assessment contains.",
    )
    for task in explanatory_requests:
        assert task_requires_tool_execution(task) is False, task


def test_conditional_connection_status_requests_route_to_tools_but_auth_explanations_do_not():
    actionable_connection_checks = (
        "If I'm not logged into GitHub, please show me the login button.",
        "When the workspace is not authenticated with the connected service, show the reconnect prompt.",
        "Check whether this GitHub account is authenticated.",
        "Verify if the connected account is still logged in.",
        "Show the connection status for this service.",
    )
    for task in actionable_connection_checks:
        assert task_requires_tool_execution(task) is True, task
        assert task_requires_model_planning(task) is True, task

    explanatory_requests = (
        "Explain what the GitHub login button does.",
        "How does OAuth authentication work?",
        "Describe how an application stores connection status.",
    )
    for task in explanatory_requests:
        assert task_requires_tool_execution(task) is False, task


def test_computer_use_is_a_capability_domain_not_a_role_restriction():
    domains = classify_capability_domains(
        "Use browser automation to navigate a web interface and inspect a public service."
    )
    assert "computer_use" in domains


def test_workspace_inventory_reads_route_to_tools_but_ordinary_lists_do_not():
    resource_tasks = (
        "List the existing workspace products.",
        "Show the files in the shared workspace.",
        "Could you list the project assets in the workspace?",
        "Inspect the private repository files.",
    )
    for task in resource_tasks:
        assert task_requires_tool_execution(task) is True, task
        assert task_requires_model_planning(task) is True, task

    explanatory_tasks = (
        "Explain how to list workspace products.",
        "List three reasons why testing matters.",
    )
    for task in explanatory_tasks:
        assert task_requires_tool_execution(task) is False, task


def test_film_assembly_and_subtitle_requests_use_tool_execution_but_explanations_do_not():
    assert task_requires_tool_execution("Assemble a feature film from these video scenes.") is True
    assert task_requires_model_planning("Assemble a feature film from these video scenes.") is True
    assert task_requires_tool_execution("Add subtitles to this video.") is True
    assert task_requires_model_planning("Add subtitles to this video.") is True
    assert task_requires_tool_execution("Caption this documentary.") is True
    assert task_requires_tool_execution("Explain how to assemble a feature film.") is False
    assert task_requires_tool_execution("Explain how to add subtitles to a video.") is False


def test_complex_text_tasks_still_receive_model_authored_plans():
    task = (
        "Write a comprehensive 12-section implementation proposal comparing the architecture, "
        "deployment, operating costs, migration strategy, security controls, testing plan, "
        "recovery procedures, staffing, milestones, risks, alternatives, and acceptance criteria."
    )
    assert task_requires_tool_execution(task) is False
    assert task_requires_model_planning(task) is True


def test_empty_task_does_not_invent_a_capability_domain():
    assert classify_capability_domains("") == []
    contract = build_universal_agent_contract("", allow_auto_spawn=False)
    assert "Determine from the full task" in contract
    assert len(UNIVERSAL_EXECUTION_PRINCIPLES) >= 7



def test_capability_catalog_covers_additional_real_world_specialties():
    domains = classify_capability_domains(
        "Design a product roadmap, secure cloud infrastructure, write a healthcare "
        "compliance training course, and analyze operational datasets."
    )

    for expected in (
        "product",
        "security",
        "infrastructure",
        "healthcare",
        "legal_compliance",
        "education",
        "data",
    ):
        assert expected in domains



def test_capability_catalog_recognizes_games_integrations_communications_and_investments():
    domains = classify_capability_domains(
        "Build a multiplayer game with level design, connect an MCP plugin and OpenAPI "
        "integration, assess a stock portfolio and venture capital valuation, then "
        "send an email newsletter to the launch audience."
    )

    for expected in ("engineering", "games", "integrations", "communications", "finance"):
        assert expected in domains



def test_multidomain_work_covers_evaluation_construction_film_and_communications():
    domains = classify_capability_domains(
        "Evaluate the feasibility of constructing a film-production service, "
        "including cinematic video editing and email outreach."
    )

    for expected in ("analysis", "engineering", "creation", "communications"):
        assert expected in domains

    contract = build_universal_agent_contract(
        "Evaluate and construct a film-production service with email outreach.",
        allow_auto_spawn=True,
    )
    assert "do not collapse it into one generic response" in contract
    assert "genuinely independent units eligible for parallel execution" in contract

def test_capability_classification_uses_word_boundaries_for_short_terms():
    # Short catalogue terms such as "app", "api", "data", and "mail" must not
    # accidentally match unrelated substrings like "happy", "rapid", or "metadata".
    domains = classify_capability_domains(
        "Keep the team happy, use rapid delivery, and inspect metadata quality."
    )
    assert "engineering" not in domains
    assert "data" not in domains

    operational = classify_capability_domains(
        "Improve operational readiness and workflow automation."
    )
    assert operational == ["operations"]

    real_capabilities = classify_capability_domains(
        "Build an application with an API integration, store the dataset, and send email."
    )
    assert "engineering" in real_capabilities
    assert "integrations" in real_capabilities
    assert "data" in real_capabilities
    assert "communications" in real_capabilities



def test_short_capability_terms_do_not_match_common_proper_nouns():
    apple_task = classify_capability_domains(
        "Research Apple stock and analyze its revenue before making a recommendation."
    )
    assert "engineering" not in apple_task
    assert "finance" in apple_task

    application_task = classify_capability_domains(
        "Build a mobile application for the Apple platform."
    )
    assert "engineering" in application_task

    api_implementation = classify_capability_domains(
        "Build an application with working API interfaces."
    )
    assert "engineering" in api_implementation
    assert "integrations" not in api_implementation

    api_connection = classify_capability_domains(
        "Connect the product to multiple external APIs."
    )
    assert "integrations" in api_connection
    assert "engineering" in api_connection


def test_text_writing_and_noun_phrases_are_not_misclassified_as_product_builds():
    text_deliverables = (
        "Write a product description for the landing page.",
        "Write a list of useful software design principles.",
        "Write a short video script about teamwork.",
        "Explain software design principles.",
    )
    for task in text_deliverables:
        assert is_product_or_service_build_task(task) is False, task
        assert task_requires_tool_execution(task) is False, task

    executable_deliverables = (
        "Write source code for a video-generation tool.",
        "Write a Python script that generates image thumbnails.",
        "Design a website for a customer support service.",
        "Design the architecture for a software platform.",
    )
    for task in executable_deliverables:
        assert is_product_or_service_build_task(task) is True, task
        assert task_requires_tool_execution(task) is True, task


def test_product_and_service_build_requests_require_real_usable_deliverables():
    assert is_product_or_service_build_task("Build a customer support SaaS product with ticket intake and reporting.")
    assert is_product_or_service_build_task("Create a productized bookkeeping service with intake, templates and a sample report.")
    assert is_product_or_service_build_task("Develop a multiplayer game with working player interactions.")
    assert not is_product_or_service_build_task("Research whether we should build a customer support service.")
    assert not is_product_or_service_build_task("Write a product description for the landing page.")

    contract = build_universal_agent_contract(
        "Build a customer support SaaS product with ticket intake and reporting.",
        allow_auto_spawn=True,
    )
    for phrase in (
        "build the requested thing",
        "complete working vertical slice",
        "actual user-facing flow",
        "real service deliverables",
        "behavior-focused checks",
        "another person or agent can actually use it",
    ):
        assert phrase in contract


def test_product_delivery_contract_covers_integrations_without_granting_permissions():
    task = "Build a dashboard and connect a public weather API and MCP reporting service."
    assert is_product_or_service_build_task(task)
    assert is_external_connection_task(task)

    contract = build_universal_agent_contract(task, allow_auto_spawn=False)
    assert "search the official MCP Registry or public OpenAPI catalogue" in contract
    assert "test the connection with a safe operation" in contract
    assert "A connection does not authorize writes" in contract
    assert "do not fabricate it or abandon the rest of the build" in contract
    assert "does not add tools, credentials, budget, permissions" in contract


def test_external_connection_contract_only_appears_for_connection_intent():
    assert is_external_connection_task("Connect this agent to a public MCP server.")
    assert is_external_connection_task("Integrate the application with an external API.")
    assert not is_external_connection_task("Compare public APIs for a future integration.")

    connect_contract = build_universal_agent_contract(
        "Connect this agent to a public MCP server.",
        allow_auto_spawn=False,
    )
    assert "External integration and connection contract" in connect_contract
    assert "confirm the connection with a safe read-only call" in connect_contract.lower()

    unrelated_contract = build_universal_agent_contract(
        "Research the best options for a future API connection.",
        allow_auto_spawn=False,
    )
    assert "External integration and connection contract" not in unrelated_contract


def test_universal_media_contract_includes_source_preserving_image_edits():
    contract = build_universal_agent_contract(
        "Edit the existing product photo and keep the original.",
        allow_auto_spawn=False,
    )
    assert "edit_workspace_image" in contract
    assert "never overwrites the source" in contract
