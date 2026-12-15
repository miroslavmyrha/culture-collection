from django.apps import AppConfig


class BiosafetyConfig(AppConfig):
    name = "cultures.biosafety"
    label = "biosafety"

    def ready(self) -> None:
        from . import checks  # noqa: F401, PLC0415 (registers the database check)
