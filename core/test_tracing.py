import pytest

from core.tracing import traced


@traced
def _double(value: int) -> int:
    """Twice the value"""

    return value * 2


def test_traced_function_behaves_as_before():
    assert _double(2) == 4
    assert _double.__name__ == "_double"
    assert _double.__doc__ == "Twice the value"


def test_generators_are_rejected():
    def numbers():
        yield 1

    with pytest.raises(TypeError):
        traced(numbers)
