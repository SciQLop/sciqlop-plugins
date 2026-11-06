from pydantic import Field

from SciQLop.components.settings import SettingsCategory
from SciQLop.components.settings.backend import ConfigEntry
from SciQLop.components.settings.backend.entry import KeyringMapping


class CocatRsSettings(ConfigEntry):
    category = SettingsCategory.PLUGINS
    subcategory = "Shared Catalogs (cocat-rs)"
    _keyring_ = KeyringMapping("server_url", "username", "password")

    # The Rust server; production /cocat/ still runs the Python one.
    server_url: str = Field(
        default="https://sciqlop.lpp.polytechnique.fr/cocat-dev/",
        description="CoCat server URL",
        json_schema_extra={"advanced": True},
    )
    username: str = Field(default="", description="CoCat username (email)")
    password: str = Field(default="", description="CoCat password",
                          json_schema_extra={"widget": "password"})
