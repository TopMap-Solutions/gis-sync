PLUGIN=gis_sync
# Single source of truth: read the version straight from metadata.txt so the ZIP
# name can never drift from the plugin's declared version again.
VERSION=$(shell sed -n 's/^version=//p' $(PLUGIN)/metadata.txt)
DIST=dist/$(PLUGIN)-$(VERSION).zip

.PHONY: test test-core test-qgis package clean

test: test-core test-qgis

test-core:
	python3 -m unittest discover -s tests/unit -v

test-qgis:
	mkdir -p /tmp/treasury-qgis-config
	QT_QPA_PLATFORM=offscreen XDG_CONFIG_HOME=/tmp/treasury-qgis-config python3 -m unittest discover -s tests/qgis -v

package: test
	mkdir -p dist
	rm -f dist/$(PLUGIN)-*.zip
	zip -rq $(DIST) $(PLUGIN) -x '*/__pycache__/*' '*.pyc'

clean:
	rm -rf dist
