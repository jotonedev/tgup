import logging
import re
from os import cpu_count, walk
from pathlib import Path

__all__ = ["cpu_count", "list_files", "phone_match", "setup_logging"]

log = logging.getLogger(__name__)


def setup_logging(level: int = logging.INFO):
    # set visualization
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    telethon_logger = logging.getLogger("telethon")
    telethon_logger.setLevel(logging.WARNING)


def _add_if_safe_file(node: Path, root_directory: Path, files: set[Path]) -> None:
    if node.is_symlink():
        log.warning("Skipping symbolic link: %s", node)
        return
    if not node.is_file():
        return
    resolved = node.resolve()
    if not resolved.is_relative_to(root_directory):
        log.warning("Skipping path outside target directory: %s", node)
        return
    files.add(resolved)


def list_files(directory: Path, *, recursively: bool = False) -> set[Path]:
    """
    List all files in a directory.
    Args:
        directory: Path to the directory.
        recursively: Whether to list files recursively.

    Returns:
        Set of file paths.
    """
    if not isinstance(directory, Path):
        directory = Path(directory)
    directory = directory.resolve()

    if not directory.exists():
        raise FileNotFoundError(f"Directory {directory} does not exist.")
    if directory.is_file():
        return {directory}

    files: set[Path] = set()
    if recursively:
        for root, dirnames, filenames in walk(directory, followlinks=False):
            root_path = Path(root)
            for dirname in list(dirnames):
                subdir = root_path / dirname
                if subdir.is_symlink():
                    log.warning("Skipping symbolic link: %s", subdir)
                    dirnames.remove(dirname)

            for filename in filenames:
                _add_if_safe_file(root_path / filename, directory, files)
    else:
        for node in directory.iterdir():
            _add_if_safe_file(node, directory, files)

    return files


def phone_match(value: str):
    """
    Validate whether the given string is a valid phone number.

    Args:
        value (str): The phone number string to validate.
                     The string may optionally include a '+' sign,
                     digits, dots, spaces, parentheses, or dashes.

    Returns:
        str: The input phone number string, if it is valid.

    Raises:
        ValueError: If the input string does not match the expected phone number format.
    """
    match = re.match(r"\+?[0-9.()\[\] \-]+", value)
    if match is None:
        raise ValueError(f"{value} is not a valid phone")
    return value


def get_number_threads() -> int:
    """
    Returns:
        int: The number of threads available to the Python interpreter.
    """
    return cpu_count()
