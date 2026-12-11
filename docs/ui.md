# User interface

Central Hub GIS Sync uses a compact QGIS dock. It follows the active QGIS theme
and uses standard QGIS and Qt controls, spacing, and icons.

## Sign in

Before connecting, the dock shows the username, password, and **Connect**
button. **Connection settings** reveals the server URL and its reset action.
The server address must use HTTPS, except during local development. The plugin
does not save the password or access token.

After sign-in, **Log out** appears in the header and the work tabs become
available.

## Work tabs

### Download

Choose a dataset and published version, then select **Load**. The plugin creates
an in-memory EPSG:4326 layer and adds it to the QGIS project. Select
**Start editing** to use the normal QGIS editing tools.

### Save

Choose an edited Central Hub layer. The dock shows how many existing and new
features have changed. Select **Refresh** if the layer list or counts are out of
date, then select **Save**.

The plugin checks the full layer and shows a short confirmation before sending
anything. Central Hub immediately publishes the save as the dataset's next
version. If the server does not allow saving for that dataset, the button
remains unavailable.

### Create New

Choose the dataset type and data year, then create an empty layer. Use the
second action to add a feature and complete its QGIS form. The button names
change to match the chosen dataset, such as **New parcels layer** and
**Add parcel**.

When the new layer is ready, use the **Save** tab to publish its first version
through Central Hub.

### Boundaries

Select **Add boundary layer** to add the selected LGU's official barangay
boundaries as a read-only reference layer.

## Layout and wording

- Fields stay close to their labels.
- Main actions are full-width and stacked for narrow docks.
- A clear gap separates input fields from actions.
- Extra height remains below the controls instead of between them.
- Temporary results and errors appear in the QGIS message bar.
- Visible labels use **version**, **download**, and **save** instead of server
  protocol terms.

The header uses the plugin's bundled TopMap Solutions logo. Action icons come
from the active QGIS or Qt theme, so no icon download or third-party icon set is
required.
