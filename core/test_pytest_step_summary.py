from pathlib import Path

import pytest

from core import pytest_step_summary

pytest_plugins = ["pytester"]


@pytest.fixture()
def summary_path(pytester, monkeypatch) -> Path:
    path = pytester.path / "summary.md"
    # Always overridden, so that in CI these don't write to the real summary
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(path))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    return path


def run(pytester):
    return pytester.runpytest_subprocess(
        "-p", "core.pytest_step_summary", "-p", "no:django"
    )


def test_lists_failures_and_errors(pytester, summary_path):
    pytester.makepyfile(
        test_example="""
        import pytest

        @pytest.fixture
        def broken():
            raise RuntimeError("fixture broke")

        def test_passes():
            pass

        def test_fails():
            assert "<a>" == "<b>"

        def test_errors(broken):
            pass
        """
    )

    run(pytester).assert_outcomes(passed=1, failed=1, errors=1)
    summary = summary_path.read_text()

    assert "## Failing tests (2)" in summary
    assert "<code>test_example.py::test_fails</code>" in summary
    assert "<code>test_example.py::test_errors (setup error)</code>" in summary
    assert "fixture broke" in summary
    assert "&lt;a&gt;" in summary
    assert "test_passes</code>" not in summary


def test_lists_collection_errors(pytester, summary_path):
    pytester.makepyfile(test_example="import does_not_exist")

    run(pytester)

    summary = summary_path.read_text()
    assert "<code>test_example.py (collect error)</code>" in summary
    assert "does_not_exist" in summary


def test_appends_to_existing_summary(pytester, summary_path):
    summary_path.write_text("Earlier content\n")
    pytester.makepyfile("def test_fails(): assert False")

    run(pytester)

    assert summary_path.read_text().startswith("Earlier content\n## Failing tests")


def test_writes_nothing_when_all_pass(pytester, summary_path):
    pytester.makepyfile("def test_passes(): pass")

    run(pytester).assert_outcomes(passed=1)

    assert not summary_path.exists()


def test_stays_under_the_size_limit(pytester, summary_path):
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("number", range(100))
        def test_fails(number):
            pytest.fail("x" * 50_000, pytrace=False)
        """
    )

    run(pytester).assert_outcomes(failed=100)

    assert summary_path.stat().st_size < 1024 * 1024
    summary = summary_path.read_text()
    assert "[truncated]" in summary
    assert "more not shown" in summary
    assert len(summary) <= pytest_step_summary.MAX_SUMMARY_BYTES + 100
