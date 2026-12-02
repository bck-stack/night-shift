import openminion
import night_shift


def test_package_versions() -> None:
    assert openminion.__version__ == "0.1.24"
    assert night_shift.__version__ == "0.1.0"
