"""Optional, locally installed personal integrations. Never download or import arbitrary names."""
from importlib import import_module

try:
    grass = import_module('skills.grass.grass')
except ModuleNotFoundError as exc:
    if exc.name not in {"skills.grass", "skills.grass.grass"}:
        raise

    class _UnavailableGrass:
        COOLDOWN = 1800

        @staticmethod
        def available():
            return False

        due = available

        @staticmethod
        def last_status():
            return {}

        @staticmethod
        def compact_result(obj):
            return {"status": "not_installed"}

        @staticmethod
        def check_status():
            return {"status": "not_installed"}

        @staticmethod
        def needs_login_notice(obj):
            return False

        @staticmethod
        def mark_login_notified():
            pass

        @staticmethod
        def format_result(obj):
            return "Grass skill is not installed."

    grass = _UnavailableGrass()
    GRASS_INSTALLED = False
else:
    GRASS_INSTALLED = True

try:
    alas = import_module("skills.alas.alas")
except ModuleNotFoundError as exc:
    if exc.name not in {"skills.alas", "skills.alas.alas"}:
        raise
    alas = None
ALAS_INSTALLED = alas is not None
