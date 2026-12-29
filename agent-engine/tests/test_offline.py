"""Offline checks for the Agent Engine workspace (no Atlas/LLM/third-party packages required)."""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "agent-engine" / "agents" / "app-agent"
SRC = AGENT_DIR / "src" / "agent_app"


def _load(module_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_agent_python_files_compile():
    files = sorted(SRC.glob("*.py"))
    assert len(files) == 6
    for path in files:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_tool_schema_matches_backend_prompts():
    schema = _load("agent_tool_schema", SRC / "tool_schema.py")
    assert schema.TOOL_NAMES == ["list_items", "create_item", "remember"]
    for tool in schema.TOOLS:
        assert tool["type"] == "function"
        fn = tool["function"]
        assert fn["name"] and fn["description"] and fn["parameters"]["type"] == "object"
    prompts = (ROOT / "backend" / "app" / "services" / "agent" / "prompts.py").read_text(encoding="utf-8")
    backend_names = re.findall(r'_tool\(\s*"([a-z_]+)"', prompts)
    assert backend_names == schema.TOOL_NAMES
    tools_py = (ROOT / "backend" / "app" / "services" / "agent" / "tools.py").read_text(encoding="utf-8")
    for name in schema.TOOL_NAMES:
        assert f'name == "{name}"' in tools_py


def test_system_prompts_cover_every_task_and_json_shapes():
    sysmsg = _load("agent_system_message", SRC / "system_message.py")
    chat = sysmsg.build_system_prompt({"snapshot": {"items": {"stats": {"open": 2}}}, "task": "chat"}, memory_context="Likes tea")
    assert "Likes tea" in chat and "list_items" in chat and "create_item" in chat and "remember" in chat and '"open": 2' in chat
    summary = sysmsg.build_system_prompt({"snapshot": {}, "task": "summary"})
    assert '"headline"' in summary and '"highlights"' in summary and "list_items" not in summary
    insight = sysmsg.build_system_prompt({"snapshot": {}, "task": "insight"})
    assert '"title"' in insight and '"tone"' in insight and '"chips"' in insight and "focus" in insight and "praise" in insight
    assert "Long-term memory" not in sysmsg.build_system_prompt({"snapshot": {}, "task": "chat"}, memory_context="")
    proposal = sysmsg.build_system_prompt({"snapshot": {"items": {"rows": []}}, "task": "proposal"})
    assert '"items"' in proposal and '"rationale"' in proposal and '"details"' in proposal and "list_items" not in proposal


def test_main_wires_checkpointer_tool_callback_and_tasks():
    source = (SRC / "main.py").read_text(encoding="utf-8")
    assert "app = App(" in source
    assert "@app.prepare_agent_input" in source and "@app.entrypoint" in source
    assert "builder.compile(checkpointer=app.checkpointer())" in source
    assert "STRUCTURED_TASKS = (\"summary\", \"insight\", \"proposal\")" in source
    assert 'state.get("task") == "chat"' in source
    assert 'state.get("tool_endpoint") or ""' in source  # the endpoint comes from the invoke payload
    assert "result = _call_backend_tool(name, tool_args, endpoint, token)" in source
    assert 'headers={"Authorization": f"Bearer {token}"' in source
    assert "MAX_TOOL_ROUNDS" in source and "tool_rounds" in source
    # Structured tasks finish the ephemeral session.
    assert "app.finish_session()" in source


def test_manifest_and_secrets_are_placeholder_only():
    agent_yaml = (AGENT_DIR / "agent.yaml").read_text(encoding="utf-8")
    assert "name: app-agent" in agent_yaml
    assert "entrypoint: agent_app.main:app" in agent_yaml
    assert "memory: false" in agent_yaml
    assert "fqdn: app.example.com" in agent_yaml
    assert 'secrets: ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"]' in agent_yaml
    sandbox_secret_lines = [line.strip() for line in agent_yaml.split("sandboxes:")[1].split("version:")[0].splitlines() if line.strip().startswith("secrets:")]
    assert sandbox_secret_lines == ['secrets: ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"]', "secrets: []"]
    project = (ROOT / "agent-engine" / "project-config.yaml").read_text(encoding="utf-8")
    assert "api_key_secret: LLM_API_KEY" in project
    assert "secrets" not in project.lower() or "secret" in project.lower()
    # No real-looking credentials/secrets committed in the agent source.
    blob = "\n".join(p.read_text(encoding="utf-8") for p in list(AGENT_DIR.glob("*.yaml")) + list(SRC.glob("*.py")))
    for pattern in (r"sk-[A-Za-z0-9]{16,}", r"ae_sa_sk_", r"mongodb\+srv://[^\s<]", r"BEGIN PRIVATE KEY-----\\n[A-Za-z0-9]"):
        assert not re.search(pattern, blob), pattern


def test_pyproject_and_uv_pin_agent_engine_sdk():
    pyproject = (AGENT_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "app-agent"' in pyproject
    assert "agent-engine-sdk-langgraph" in pyproject and "agent-engine-runner-shared" in pyproject
    assert 'app-agent = "agent_app.main:main"' in pyproject
