"""QGIS plugin entry point."""


def classFactory(iface):
    """Create the plugin instance. QGIS calls this function."""
    from .plugin import GisSyncPlugin

    return GisSyncPlugin(iface)
