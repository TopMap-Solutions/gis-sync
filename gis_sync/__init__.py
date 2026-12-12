"""QGIS plugin entry point."""

PLUGIN_VERSION = "0.7.5"


def classFactory(iface):
    """Create the plugin instance. QGIS calls this function."""
    from .plugin import GisSyncPlugin

    return GisSyncPlugin(iface)
