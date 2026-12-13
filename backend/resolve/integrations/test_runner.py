"""TestRunnerAdapter (CONTRACTS §5.2, Session 2): run CollectPro's tests for a worktree in an
isolated, throwaway container.

- Image TEST_RUNNER_IMAGE (collectpro-test:latest; entrypoint /usr/local/bin/run_tests).
- network_mode="none", mem_limit=1g, 1 CPU, wall clock TEST_RUNNER_TIMEOUT_S.
- The `resolve_workspaces` volume is mounted so the worktree is at /repo (volume subpath; falls back
  to mounting the volume and symlinking /repo when the daemon has no subpath support).
- The Docker socket is never mounted into the test container.
- Results: JUnit XML /repo/.results/{unit,acceptance}.xml → TestReport. Container failures,
  timeouts and missing reports are `infrastructure` errors, distinct from test failures.
"""

from __future__ import annotations

import contextlib
import shutil
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from pydantic import BaseModel, Field

from resolve.core.logging import get_logger
from resolve.core.settings import get_settings

log = get_logger(__name__)

TRACE_EXCERPT_CHARS = 1500
RAW_TAIL_CHARS = 4000


class TestFailure(BaseModel):
    __test__ = False
    suite: str  # unit | acceptance
    test: str
    message: str
    trace_excerpt: str


class TestReport(BaseModel):
    __test__ = False
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    duration_s: float = 0.0
    failures: list[TestFailure] = Field(default_factory=list)
    raw_tail: str = ""
    exit_code: int | None = None
    infrastructure_error: str | None = None  # container failed / timed out / no report
    suites: dict[str, dict] = Field(default_factory=dict)
    command: str = ""

    @property
    def ok(self) -> bool:
        return self.infrastructure_error is None and self.failed == 0 and self.errors == 0 and self.passed > 0


def parse_junit(path: Path, suite: str) -> tuple[dict, list[TestFailure]]:
    tree = ET.parse(path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "time": 0.0}
    failures: list[TestFailure] = []
    for s in suites:
        counts["tests"] += int(s.get("tests", 0) or 0)
        counts["failures"] += int(s.get("failures", 0) or 0)
        counts["errors"] += int(s.get("errors", 0) or 0)
        counts["skipped"] += int(s.get("skipped", 0) or 0)
        counts["time"] += float(s.get("time", 0) or 0)
        for case in s.iter("testcase"):
            for kind in ("failure", "error"):
                el = case.find(kind)
                if el is None:
                    continue
                name = f"{case.get('classname', '')}::{case.get('name', '')}".strip(":")
                text = (el.text or "").strip()
                failures.append(TestFailure(
                    suite=suite,
                    test=name,
                    message=(el.get("message") or kind)[:500],
                    trace_excerpt=text[-TRACE_EXCERPT_CHARS:],
                ))
    return counts, failures


class DockerTestRunner:
    def __init__(self):
        self.s = get_settings()

    def _client(self):
        import docker

        return docker.from_env(version="auto", timeout=60)

    def _sub_path(self, workspace_path: str) -> str:
        root = Path(self.s.workspaces_dir).resolve()
        wp = Path(workspace_path).resolve()
        if root not in wp.parents:
            raise ValueError(f"workspace {workspace_path} is not under {root}")
        return wp.relative_to(root).as_posix()

    def run(self, workspace_path: str, *, selection: str | None = None, include_acceptance: bool = True) -> TestReport:
        import docker
        from docker.types import Mount

        sub = self._sub_path(workspace_path)
        results_dir = Path(workspace_path) / ".results"
        shutil.rmtree(results_dir, ignore_errors=True)
        env = {"TEST_SELECTION": selection or "tests", "INCLUDE_ACCEPTANCE": "1" if include_acceptance else "0"}
        command = f"run_tests TEST_SELECTION={env['TEST_SELECTION']!r} INCLUDE_ACCEPTANCE={env['INCLUDE_ACCEPTANCE']}"
        common = dict(
            image=self.s.test_runner_image,
            environment=env,
            network_mode="none",
            mem_limit="1g",
            nano_cpus=1_000_000_000,
            detach=True,
            labels={"resolve.role": "test-runner", "resolve.workspace": sub},
        )
        report = TestReport(command=command)
        started = time.monotonic()
        container = None
        try:
            client = self._client()
            try:
                m = Mount(target="/repo", source=self.s.workspaces_volume, type="volume")
                m["VolumeOptions"] = {"Subpath": sub}
                container = client.containers.run(mounts=[m], **common)
            except docker.errors.APIError as exc:
                if "ubpath" not in str(exc) and "VolumeOptions" not in str(exc):
                    raise
                log.info("volume subpath unsupported; using symlink mount", extra={"error": str(exc)[:200]})
                m = Mount(target="/workspaces", source=self.s.workspaces_volume, type="volume")
                container = client.containers.run(
                    mounts=[m],
                    entrypoint=["/bin/sh", "-c",
                                f"rmdir /repo 2>/dev/null; ln -sfn /workspaces/{sub} /repo && exec /usr/local/bin/run_tests"],
                    **common,
                )
            try:
                result = container.wait(timeout=self.s.test_runner_timeout_s)
                report.exit_code = int(result.get("StatusCode", -1))
            except Exception as exc:  # requests ReadTimeout / ConnectionError
                report.infrastructure_error = f"test run timed out after {self.s.test_runner_timeout_s}s ({exc.__class__.__name__})"
                with contextlib.suppress(Exception):
                    container.kill()
            try:
                logs = container.logs(stdout=True, stderr=True).decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                logs = ""
            report.raw_tail = logs[-RAW_TAIL_CHARS:]
        except docker.errors.ImageNotFound:
            report.infrastructure_error = f"test image {self.s.test_runner_image} not found (build collectpro-test)"
        except docker.errors.DockerException as exc:
            report.infrastructure_error = f"docker error: {str(exc)[:500]}"
        finally:
            if container is not None:
                with contextlib.suppress(Exception):
                    container.remove(force=True)
        report.duration_s = round(time.monotonic() - started, 2)
        if report.infrastructure_error:
            return report

        expected = ["unit"] + (["acceptance"] if include_acceptance else [])
        for suite in expected:
            xml_path = results_dir / f"{suite}.xml"
            if not xml_path.exists():
                report.infrastructure_error = (
                    f"no JUnit report for the {suite} suite (exit code {report.exit_code}); "
                    "the container failed before tests ran"
                )
                continue
            try:
                counts, failures = parse_junit(xml_path, suite)
            except ET.ParseError as exc:
                report.infrastructure_error = f"unreadable JUnit report for {suite}: {exc}"
                continue
            report.suites[suite] = counts
            report.failed += counts["failures"]
            report.errors += counts["errors"]
            report.skipped += counts["skipped"]
            report.passed += counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"]
            report.failures.extend(failures)
        return report
