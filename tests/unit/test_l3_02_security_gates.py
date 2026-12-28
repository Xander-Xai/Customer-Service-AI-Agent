"""Security-gate contracts for L3-02.

These tests pin the deployment security boundary between host secrets and the
Docker build context, the CI publication/deployment gates, Redis durability
policy, and production Redis credential validation.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERIGNORE = REPO_ROOT / ".dockerignore"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
BASE_COMPOSE = REPO_ROOT / "deploy" / "compose" / "docker-compose.yml"
PROD_COMPOSE = REPO_ROOT / "deploy" / "compose" / "docker-compose.prod.yml"


def _dockerignore_lines() -> list[str]:
    return [
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _workflow() -> dict:
    return yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))


def _workflow_triggers(workflow: dict) -> dict:
    return workflow.get("on") or workflow.get(True) or {}


def _job(workflow: dict, name: str) -> dict:
    return workflow["jobs"][name]


def _job_if(workflow: dict, name: str) -> str:
    return str(_job(workflow, name).get("if") or "")


def _compose_services(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["services"]


class TestDockerignoreExclusions:
    @pytest.mark.unit
    @pytest.mark.parametrize(
        "pattern",
        [
            "secrets/",
            "deploy/nginx/ssl/",
            "deploy/monitoring/secrets/*",
            ".scratch/",
            "deploy/compose/*.env*",
        ],
    )
    def test_sensitive_host_paths_are_excluded_from_build_context(self, pattern: str) -> None:
        lines = _dockerignore_lines()
        assert pattern in lines, (
            f".dockerignore must exclude {pattern!r} so host secrets, TLS material, "
            f"scratch dumps and env files never enter the Docker build context; got {lines!r}"
        )

    @pytest.mark.unit
    def test_monitoring_secret_placeholders_remain_available_when_excluding_secrets(self) -> None:
        lines = _dockerignore_lines()
        ignore_at = lines.index("deploy/monitoring/secrets/*")
        readme_at = lines.index("!deploy/monitoring/secrets/README.md")
        assert readme_at > ignore_at, (
            "the README exception must follow the wildcard ignore so the documented "
            "monitoring secret layout remains in the build context"
        )
        if (REPO_ROOT / "deploy" / "monitoring" / "secrets" / ".gitkeep").exists():
            gitkeep_at = lines.index("!deploy/monitoring/secrets/.gitkeep")
            assert gitkeep_at > ignore_at


class TestCiPermissionsAndGates:
    @pytest.mark.unit
    def test_top_level_permissions_are_read_only(self) -> None:
        workflow = _workflow()
        assert workflow.get("permissions") == {"contents": "read"}, (
            "CI must default to least privilege at workflow level; got "
            f"{workflow.get('permissions')!r}"
        )

    @pytest.mark.unit
    def test_build_and_push_keeps_packages_write_job_permission(self) -> None:
        build = _job(_workflow(), "build-and-push")
        assert build.get("permissions") == {"contents": "read", "packages": "write"}, (
            "the publication job must explicitly retain packages: write while "
            "keeping contents read-only"
        )

    @pytest.mark.unit
    def test_build_and_push_runs_only_for_release_tags_or_manual_dispatch(self) -> None:
        workflow = _workflow()
        condition = _job_if(workflow, "build-and-push")
        assert "refs/heads/main" not in condition, (
            "build-and-push must not run on arbitrary main pushes: " + condition
        )
        assert "workflow_dispatch" in condition, (
            "explicit workflow_dispatch must be allowed to publish: " + condition
        )
        assert "refs/tags/v" in condition, (
            "release tags (v*.*.*) must be allowed to publish: " + condition
        )

    @pytest.mark.unit
    def test_deploy_runs_only_for_release_tags_or_manual_dispatch(self) -> None:
        workflow = _workflow()
        condition = _job_if(workflow, "deploy")
        assert "refs/heads/main" not in condition, (
            "deploy must never run automatically on an ordinary main push: " + condition
        )
        assert "workflow_dispatch" in condition, (
            "explicit workflow_dispatch must be allowed to deploy: " + condition
        )
        assert "refs/tags/v" in condition, (
            "release tags (v*.*.*) must be allowed to deploy: " + condition
        )

    @pytest.mark.unit
    def test_workflow_accepts_release_tags_and_manual_dispatch(self) -> None:
        triggers = _workflow_triggers(_workflow())
        assert "workflow_dispatch" in triggers, "workflow_dispatch trigger is missing"
        push = triggers.get("push") or {}
        tags = push.get("tags") or []
        assert "v*.*.*" in tags, f"push trigger must accept release tags v*.*.*; got tags={tags!r}"

    @pytest.mark.unit
    def test_latest_tag_is_gated_to_tag_or_manual_dispatch(self) -> None:
        steps = _job(_workflow(), "build-and-push")["steps"]
        metadata = [
            step for step in steps if str(step.get("uses", "")).startswith("docker/metadata-action")
        ]
        assert len(metadata) == 1, "build-and-push must keep a metadata-action step"
        tags = str(metadata[0]["with"]["tags"])
        latest_lines = [line for line in tags.splitlines() if "value=latest" in line]
        assert latest_lines, "the metadata tags must declare how latest is produced"
        assert all("enable=" in line for line in latest_lines), (
            "mutable latest must not be produced unconditionally: " + repr(latest_lines)
        )
        assert all(
            "workflow_dispatch" in line or "ref_type" in line or "startsWith" in line
            for line in latest_lines
        ), "latest enablement must be gated to a release tag or workflow_dispatch"


class TestComposeRedisSecurity:
    @pytest.mark.unit
    def test_base_redis_uses_noeviction_policy(self) -> None:
        redis = _compose_services(BASE_COMPOSE)["redis"]
        command = redis.get("command")
        command_text = " ".join(command) if isinstance(command, list) else str(command)
        assert "--maxmemory-policy noeviction" in command_text, (
            "Redis must use noeviction so lock/session/security keys are never "
            f"silently evicted; got command={command_text!r}"
        )
        assert "allkeys-lru" not in command_text

    @pytest.mark.unit
    def test_prod_redis_requires_password_without_insecure_default(self) -> None:
        text = PROD_COMPOSE.read_text(encoding="utf-8")
        assert "REDIS_PASSWORD:?" in text, (
            "production compose must fail fast when REDIS_PASSWORD is missing "
            "instead of falling back to a default password"
        )
        assert "REDIS_PASSWORD is required" in text
        assert (
            "REDIS_PASSWORD:-changeme" not in text
        ), "production compose must not retain the insecure changeme fallback"


class TestRedisCredentialValidation:
    @pytest.mark.unit
    def test_redis_url_password_validator_accepts_valid_production_password(self) -> None:
        from core import config as config_module

        assert (
            config_module.validate_redis_url_password(
                dev_mode=False,
                redis_url="redis://:S3cur3-random-value@redis:6379/0",
            )
            == []
        )

    @pytest.mark.unit
    @pytest.mark.parametrize(
        "redis_url",
        [
            "redis://:changeme@redis:6379/0",
            "redis://:CHANGEME@redis:6379/0",
            "redis://@redis:6379/0",
            "redis://redis:6379/0",
            "rediss://:changeme@redis:6380/0",
        ],
    )
    def test_production_rejects_empty_or_changeme_redis_password(self, redis_url: str) -> None:
        from core import config as config_module

        errors = config_module.validate_redis_url_password(dev_mode=False, redis_url=redis_url)
        assert errors, f"production validation accepted insecure Redis URL {redis_url!r}"
        assert any("Redis" in error or "REDIS" in error for error in errors)

    @pytest.mark.unit
    def test_dev_mode_allows_changeme_redis_password(self) -> None:
        from core import config as config_module

        assert (
            config_module.validate_redis_url_password(
                dev_mode=True,
                redis_url="redis://:changeme@redis:6379/0",
            )
            == []
        )

    @pytest.mark.unit
    def test_non_redis_url_is_out_of_scope(self) -> None:
        from core import config as config_module

        assert (
            config_module.validate_redis_url_password(
                dev_mode=False,
                redis_url="postgresql://user:changeme@db:5432/app",
            )
            == []
        )

    @staticmethod
    def _invoke_validation(monkeypatch: pytest.MonkeyPatch, redis_url: str, *, dev_mode: bool):
        from core import config as config_module
        from core import industrial as industrial_module

        monkeypatch.setattr(industrial_module, "industrial_enabled", lambda: False)
        for name in (
            "validate_timeout_invariants",
            "timeout_invariant_recommendations",
            "validate_hitl_settings",
            "validate_session_encryption_settings",
            "validate_database_pool_settings",
            "validate_app_database_dsn",
            "validate_session_encryption_required",
            "validate_checkpoint_settings",
            "validate_mcp_settings",
            "validate_tool_settings",
            "validate_distributed_runtime_settings",
        ):
            monkeypatch.setattr(config_module, name, lambda *a, **k: [])

        monkeypatch.setattr(config_module, "_DEV_MODE", dev_mode)
        monkeypatch.setattr(config_module, "IS_WORKER_PROCESS", True)
        monkeypatch.setattr(config_module, "REDIS_URL", redis_url)
        monkeypatch.setattr(config_module, "OPENAI_API_KEY", "sk-prod-valid-value-for-test")
        return config_module.validate_required_config()

    @pytest.mark.unit
    def test_validate_required_config_rejects_changeme_in_production(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from core import config as config_module

        with pytest.raises(config_module.ConfigurationError):
            self._invoke_validation(
                monkeypatch,
                "redis://:changeme@redis:6379/0",
                dev_mode=False,
            )
        captured = capsys.readouterr()
        assert "Redis" in captured.err or "REDIS" in captured.err, (
            "the startup validation failure must identify the Redis credential "
            f"problem; stderr was:\n{captured.err}"
        )

    @pytest.mark.unit
    def test_validate_required_config_accepts_valid_redis_password_in_production(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._invoke_validation(
            monkeypatch,
            "redis://:S3cur3-random-value@redis:6379/0",
            dev_mode=False,
        )

    @pytest.mark.unit
    def test_validate_required_config_skips_redis_password_gate_in_dev(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._invoke_validation(
            monkeypatch,
            "redis://:changeme@redis:6379/0",
            dev_mode=True,
        )

    @pytest.mark.unit
    def test_regex_compat_placeholder_is_not_left_in_prod_compose(self) -> None:
        text = PROD_COMPOSE.read_text(encoding="utf-8")
        assert not re.search(r"REDIS_PASSWORD:-\s*changeme", text)
